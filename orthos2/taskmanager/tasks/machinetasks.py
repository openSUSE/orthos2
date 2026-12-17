import logging
from typing import Any, Callable, Dict, Optional, Tuple

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.formats import date_format

from orthos2.data.models import Machine, ServerConfig
from orthos2.taskmanager.models import Task, TaskManager
from orthos2.taskmanager.tasks.notifications import SendMachineStatusChange
from orthos2.utils.machinechecks import get_installations, get_status_ip, login_test
from orthos2.utils.misc import sync, wrap80
from orthos2.utils.prometheus import Prometheus
from orthos2.utils.ssh import SSH

logger = logging.getLogger("tasks")


def _cached_probe_success_map(job: str) -> Dict[str, bool]:
    """
    Fetch `Prometheus.probe_success_map(job)`, cached briefly.

    This way a fleet-wide nightly rescan (many `MachineCheck` task instances running close together)
    only queries Prometheus once per job rather than once per machine.
    """
    result = cache.get_or_set(
        f"prometheus_probe_success_map:{job}",
        lambda: Prometheus.get_instance().probe_success_map(job),
        timeout=300,
    )
    return result if result is not None else {}


def _status_snapshot(machine: Machine) -> Dict[str, Any]:
    """
    Return the reachability of a machine as a JSON-serialisable dict, as passed to `SendMachineStatusChange`.

    A machine counts as "up" if it answers to ping or its SSH port is open.
    """
    return {
        "up": bool(machine.status_ping or machine.status_ssh),
        "ipv4": machine.get_status_ipv4_display(),
        "ipv6": machine.get_status_ipv6_display(),
        "ssh": bool(machine.status_ssh),
        "login": bool(machine.status_login),
    }


class MachineCheck(Task):
    """
    Checks a machine.
    """

    class Scan:
        class Action:
            STATUS = "status"
            INSTALLATIONS = "installations"
            ALL = "all"

            as_list = [STATUS, INSTALLATIONS, ALL]

        STATUS = 0
        INSTALLATIONS = 2
        ALL = 99

        as_list = [STATUS, INSTALLATIONS, ALL]

        @classmethod
        def to_str(cls, index: int) -> str:
            """
            Returns scan option as string by index.
            """
            for type_tuple in MachineCheck.SCAN_CHOICES:
                if int(index) == type_tuple[0]:
                    return type_tuple[1]
            raise Exception("Scan option '{}' doesn't exist!".format(index))

        @classmethod
        def to_int(cls, name: str) -> int:
            """
            Returns scan option as integer if name matches.
            """
            for type_tuple in MachineCheck.SCAN_CHOICES:
                if name.lower() == type_tuple[1].lower():
                    return type_tuple[0]
            raise Exception("Unknown scan option '{}'!".format(name))

    SCAN_CHOICES = (
        (Scan.STATUS, Scan.Action.STATUS),
        (Scan.INSTALLATIONS, Scan.Action.INSTALLATIONS),
        (Scan.ALL, Scan.Action.ALL),
    )

    def __init__(self, fqdn: str, scan: int) -> None:
        self.fqdn = fqdn
        self.scan = scan
        self.machine: Optional[Machine] = None
        self.online: Optional[bool] = None

    def _get_methods(self) -> Tuple[Callable[[], None], ...]:
        """
        Returns all check-methods for the respective scans.
        """
        methods = {
            self.Scan.STATUS: (self.status,),
            self.Scan.INSTALLATIONS: (self.installations,),
            self.Scan.ALL: (
                self.status,
                self.status_ip,
                self.installations,
            ),
        }

        return methods[self.scan]

    def set_scan(self, scan: int) -> None:
        """
        Set the scan scope.
        """
        self.scan = scan

    def status(self) -> None:
        """
        Checks ping, SSH and login status.

        Ping (IPv4/IPv6) and SSH-port reachability are
        sourced from Prometheus (the mgmt_cluster monitoring stack scrapes blackbox_exporter
        probes for every host and BMC); only the SSH login test is still performed locally,
        since no exporter can test a real login without being handed credentials.
        """
        if self.machine is None:
            raise ValueError("Machine not set!")

        old_status = _status_snapshot(self.machine)

        self.machine.status_ipv4 = Machine.StatusIP.UNREACHABLE
        self.machine.status_ipv6 = Machine.StatusIP.UNREACHABLE
        self.machine.status_ssh = False
        self.machine.status_login = False

        if self.machine.check_connectivity > Machine.Connectivity.NONE:
            ipv4_map = _cached_probe_success_map(settings.PROMETHEUS_ICMP_IPV4_JOB)
            ipv6_map = _cached_probe_success_map(settings.PROMETHEUS_ICMP_IPV6_JOB)

            if ipv4_map.get(self.fqdn):
                self.machine.status_ipv4 = Machine.StatusIP.REACHABLE
            if ipv6_map.get(self.fqdn):
                self.machine.status_ipv6 = Machine.StatusIP.REACHABLE

            if (
                self.machine.status_ping
                and self.machine.check_connectivity > Machine.Connectivity.PING
            ):
                ssh_map = _cached_probe_success_map(settings.PROMETHEUS_SSH_JOB)
                self.machine.status_ssh = bool(ssh_map.get(self.fqdn))

                if (
                    self.machine.status_ssh
                    and self.machine.check_connectivity > Machine.Connectivity.SSH
                ):
                    self.machine.status_login = login_test(self.fqdn)

            if self.machine.has_bmc():
                bmc = self.machine.bmc
                bmc.status_ipv4 = (
                    Machine.StatusIP.REACHABLE
                    if ipv4_map.get(bmc.fqdn)
                    else Machine.StatusIP.UNREACHABLE
                )
                bmc.status_ipv6 = (
                    Machine.StatusIP.REACHABLE
                    if ipv6_map.get(bmc.fqdn)
                    else Machine.StatusIP.UNREACHABLE
                )
                bmc.last_check = timezone.now()
                bmc.save()
        self.online = bool(self.machine.status_login)
        self.machine.save()

        self._notify_status_change(old_status, _status_snapshot(self.machine))

    def _notify_status_change(
        self, old_status: Dict[str, Any], new_status: Dict[str, Any]
    ) -> None:
        """
        Queue a mail to the reserving user if the machine went down or came up again.

        Nothing is queued if the status-change mails are disabled (ServerConfig `mail.notify.statuschange`), the
        machine isn't reserved, is administrative or has its connectivity check disabled (the status is then forced to
        "down"), or if the machine has never been checked before (the previous status is meaningless).
        """
        machine = self.machine
        if machine is None:
            raise ValueError("Machine not set!")

        if old_status["up"] == new_status["up"]:
            return
        if machine.reserved_by is None:
            return
        if machine.administrative or machine.system.administrative:
            return
        if machine.check_connectivity == Machine.Connectivity.NONE:
            return
        never_checked = Machine._meta.get_field("last_check").get_default()
        if machine.last_check is None or machine.last_check == never_checked:
            return
        if not ServerConfig.get_server_config_manager().bool_by_key(
            "mail.notify.statuschange"
        ):
            return

        logger.info(
            "%s is %s, queue status mail",
            self.fqdn,
            "up again" if new_status["up"] else "down",
        )
        TaskManager.add(
            SendMachineStatusChange(
                self.fqdn, old_status, new_status, timezone.now().isoformat()
            )
        )

    def status_ip(self) -> None:
        """
        Collect IPv4/IPv6 status.
        """
        if self.machine is None:
            raise ValueError("Machine not set!")

        if not self.machine.collect_system_information:
            logger.debug("Status IP: collecting system information disabled... skip")
            return

        if self.online is False:
            return

        machine_ = get_status_ip(self.fqdn)
        if isinstance(machine_, bool) or not machine_:
            return

        if machine_:
            sync(self.machine, machine_)

    def installations(self) -> None:
        """
        Collect all installations/distributions.
        """
        if not self.machine.collect_system_information:  # type: ignore
            logger.debug(
                "Installations: collecting system information disabled... skip"
            )
            return

        if self.online is False:
            return

        installations_ = get_installations(self.fqdn)

        if isinstance(installations_, bool) or not installations_:
            return

        logger.debug("Drop installations for '%s'...", self.fqdn)
        self.machine.installations.all().delete()  # type: ignore

        for installation in installations_:
            installation.save()

    def execute(self) -> None:
        """
        Executes the task.
        """
        try:
            self.machine = Machine.objects.get(fqdn=self.fqdn)  # type: ignore
        except Machine.DoesNotExist:
            logger.error("Machine does not exist: fqdn=%s", self.fqdn)
            return

        for func in self._get_methods():
            func()

        self.machine.last_check = timezone.now()  # type: ignore
        self.machine.save()  # type: ignore


class RegenerateMOTD(Task):
    """
    Regenerates the MOTD of a machine.
    """

    def __init__(self, fqdn: str) -> None:
        self.fqdn = fqdn

    def execute(self) -> Optional[bool]:  # type: ignore
        """
        Executes the task.
        """
        if not ServerConfig.get_server_config_manager().bool_by_key(
            "orthos.debug.motd.write"
        ):
            logger.warning("Disabled: set 'orthos.debug.motd.write' to 'true'")
            return None

        BEGIN = "-" * 69 + " Orthos{ --"
        LINE = "-" * 80
        END = "-" * 69 + " Orthos} --"

        try:
            machine = Machine.objects.get(fqdn=self.fqdn)
        except Machine.DoesNotExist:
            logger.error("Machine does not exist: fqdn=%s", self.fqdn)
            return None

        conn = None
        try:
            conn = SSH(machine.fqdn)
            conn.connect()
            motd = conn.get_file("/etc/motd.orthos", "w")
            print(BEGIN, file=motd)
            print(
                "Machine of the ARCH team. Contact <{}> for problems.".format(
                    machine.get_support_contact()
                ),
                file=motd,
            )
            if machine.comment:
                print("INFO: " + machine.comment, file=motd)
            if machine.administrative:
                print(
                    "This machine is an administrative machine. DON'T TOUCH!", file=motd
                )
            if machine.reserved_by:
                print(LINE, file=motd)
                if machine.is_reserved_infinite() or machine.reserved_until is None:
                    print(
                        "This machine is RESERVED by {} (infinite).".format(
                            machine.reserved_by
                        ),
                        file=motd,
                    )
                else:
                    print(
                        "This machine is RESERVED by {} until {}.".format(
                            machine.reserved_by,
                            date_format(
                                timezone.localtime(machine.reserved_until),
                                "SHORT_DATETIME_FORMAT",
                            ),
                        ),
                        file=motd,
                    )
                print("", file=motd)
                print(wrap80(machine.reserved_reason), file=motd)  # type: ignore
            print(END, file=motd)
            motd.close()
            script_result = conn.execute_script_remote("machine_sync_motd.sh")
            if script_result is None:
                raise RuntimeError(
                    "Script result for machine_sync_motd.sh wasn't available"
                )
            _stdout, stderr, exitstatus = script_result

            if exitstatus != 0:
                logger.exception("(%s) %s", machine.fqdn, stderr)
                raise Exception(stderr)

        except SSH.Exception as e:
            logger.error("(%s) %s", machine.fqdn, e)
            return False
        except IOError as e:
            logger.error("(%s) %s", machine.fqdn, e)
            return False
        finally:
            if conn:
                conn.close()
