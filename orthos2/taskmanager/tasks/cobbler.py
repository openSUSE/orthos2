import logging
from typing import Dict, List, Optional

from django.conf import settings
from django.db.models import QuerySet

from orthos2.data.models import Domain, Machine, RemotePowerDevice, ServerConfig
from orthos2.taskmanager.models import Task
from orthos2.utils.cobbler import CobblerServer
from orthos2.utils.ssh import SSH

logger = logging.getLogger("tasks")


class RegenerateCobbler(Task):
    """
    Regenerates the Cobbler configurations for IPv4/IPv6.
    """

    def __init__(self, domain_id: Optional[int] = None):
        self._domain_id = domain_id

    def _get_domains(self) -> QuerySet["Domain"]:
        """
        Returns network domain(s) for which Cobbler entries should be regenerated.

        Return all if no
        domain ID is given.
        """
        if self._domain_id:
            return Domain.objects.filter(pk=self._domain_id)
        else:
            return Domain.objects.all()

    def execute(self) -> None:
        """
        Executes the task.
        """
        if settings.DEBUG and not ServerConfig.get_server_config_manager().bool_by_key(
            "orthos.debug.dhcp.write"
        ):
            logger.warning("Disabled: set 'orthos.debug.dhcp.write' to 'true'")
            return

        try:
            domains = self._get_domains()
            logger.info("--- Start Cobbler deployment ---")
            for domain in domains:

                if not domain.cobbler_server:
                    logger.info(
                        "Domain '%s' has no Cobbler server... skip", domain.name
                    )
                    continue

                if domain.machine_set.count() == 0:
                    logger.info("Domain '%s' has no machines... skip", domain.name)
                    continue

                logger.info("Generate Cobbler configuration for '%s'...", domain.name)

                # deploy generated DHCP files on all servers belonging to one domain
                try:
                    logger.info("* Cobbler deployment started...")
                    machines = Machine.active_machines.filter(fqdn_domain=domain.pk)
                    remote_power_devices = RemotePowerDevice.objects.filter(
                        domain=domain
                    )
                    server_obj = CobblerServer(domain)
                    # Writes the machines too, in the order that Cobbler's duplicate MAC check requires.
                    shared_bmc_systems = server_obj.reconcile_shared_bmcs(machines)
                    server_obj.deploy_remotepowerdevices(remote_power_devices)
                    if ServerConfig.get_server_config_manager().bool_by_key(
                        "cobbler.prune.enabled", fallback=False
                    ):
                        dry_run = ServerConfig.get_server_config_manager().bool_by_key(
                            "cobbler.prune.dryrun", fallback=True
                        )
                        orthos_fqdns = set(machines.values_list("fqdn", flat=True))
                        orthos_fqdns.update(shared_bmc_systems)
                        orthos_fqdns.update(
                            remote_power_devices.values_list("fqdn", flat=True)
                        )
                        stale_fqdns = server_obj.prune_stale(
                            orthos_fqdns, dry_run=dry_run
                        )
                        logger.info(
                            "* Cobbler stale entries found=%s entries=%s",
                            len(stale_fqdns),
                            stale_fqdns,
                        )
                    logger.info("* Cobbler deployment finished successfully")
                except Exception as e:
                    message = "* Cobbler deployment failed; {}".format(e)
                    if isinstance(e, (SystemError, SyntaxError)):
                        logger.exception(message)
                    else:
                        logger.exception(message)

        except SSH.Exception as e:
            logger.exception(e)
        except Exception as e:
            logger.exception(e)
        finally:
            logger.info("--- Cobbler deployment finished ---")


class UpdateCobblerMachine(Task):
    def __init__(self, domain_id: int, machine_id: int) -> None:
        self._domain_id = domain_id
        self._machine_id = machine_id

    def execute(self) -> None:
        try:
            domain = Domain.objects.get(pk=self._domain_id)
            machine = Machine.objects.get(pk=self._machine_id)
            logger.info("Cobbler update started")
            if not domain.cobbler_server:
                logger.info(
                    "Domain '%s' has no Cobbler server... aborting", domain.name
                )
                return
            logger.info(
                "Generate Cobbler update configuration for '%s'...", machine.fqdn
            )
            # deploy generated DHCP files on all servers belonging to one domain
            cobbler_server_obj = CobblerServer(domain)
            try:
                logger.info("* Cobbler deployment started...")
                cobbler_server_obj.update_or_add(machine)
                logger.info("* Cobbler deployment finished successfully")
            except Exception as e:
                message = "* Cobbler deployment failed; {}".format(e)
                if isinstance(e, (SystemError, SyntaxError)):
                    logger.exception(message)
                else:
                    logger.exception(message)
        except Domain.DoesNotExist:
            logger.error("No Domain with id %s, aborting", self._domain_id)
        except Domain.MultipleObjectsReturned:
            logger.error("Multiple Domains with id %s, aborting", self._domain_id)
        except Machine.DoesNotExist:
            logger.error("No Machine with id %s, aborting", self._machine_id)
        except Machine.MultipleObjectsReturned:
            logger.error("Multiple Machines with id %s, aborting", self._machine_id)
            return
        except Exception as e:
            logger.exception(e)
        finally:
            logger.info("--- Cobbler deployment finished ---")


class SyncEnclosureBMCs(Task):
    """
    Writes the machines and shared BMCs of an enclosure to every Cobbler server that serves one of its machines.

    All other Cobbler servers only get the dedicated systems removed that are not wanted anymore, as the last users of
    a shared BMC may have left a server together (enclosure deleted, machines deleted or deactivated at once). The
    enclosure may not exist anymore.
    """

    def __init__(self, enclosure_id: int) -> None:
        self._enclosure_id = enclosure_id

    def execute(self) -> None:
        machines_by_server: Dict[int, List[Machine]] = {}
        domain_by_server: Dict[int, Domain] = {}
        machines = (
            Machine.active_machines.filter(enclosure_id=self._enclosure_id)
            .select_related("fqdn_domain")
            .order_by("pk")
        )
        for machine in machines:
            server_id = machine.fqdn_domain.cobbler_server_id
            if server_id is None:
                continue
            machines_by_server.setdefault(server_id, []).append(machine)
            domain_by_server.setdefault(server_id, machine.fqdn_domain)
        for server_id, server_machines in machines_by_server.items():
            domain = domain_by_server[server_id]
            try:
                CobblerServer(domain).reconcile_shared_bmcs(server_machines)
            except Exception:
                logger.exception(
                    "Syncing the BMCs of enclosure %s via the Cobbler server of domain %s failed",
                    self._enclosure_id,
                    domain.name,
                )
        cleaned_servers = set(machines_by_server)
        for domain in Domain.objects.filter(cobbler_server__isnull=False).order_by(
            "pk"
        ):
            server_id = domain.cobbler_server_id
            if server_id is None or server_id in cleaned_servers:
                continue
            cleaned_servers.add(server_id)
            try:
                server = CobblerServer(domain)
                server.remove_unwanted_shared_bmc_systems()
                server.strip_enclosure_bmcs_from_inactive_machines()
            except Exception:
                logger.exception(
                    "Removing unwanted shared BMC systems via the Cobbler server of domain %s failed",
                    domain.name,
                )


class UpdateCobblerRemotePowerDevice(Task):
    """
    Updates the Cobbler configuration for a specific Remote Power Device.
    """

    def __init__(self, device_id: int) -> None:
        self._device_id = device_id

    def execute(self) -> None:
        try:
            remote_power_device = RemotePowerDevice.objects.get(pk=self._device_id)
            cobbler_server_obj = CobblerServer(remote_power_device.domain)
            try:
                logger.info("* Cobbler deployment started...")
                cobbler_server_obj.deploy_remotepowerdevices([remote_power_device])
                logger.info("* Cobbler deployment finished successfully")
            except Exception as e:
                message = "* Cobbler deployment failed; {}".format(e)
                if isinstance(e, (SystemError, SyntaxError)):
                    logger.exception(message)
                else:
                    logger.exception(message)
        except RemotePowerDevice.DoesNotExist:
            logger.error(
                "No Remote Power Devices with id %s, aborting", self._device_id
            )
        except RemotePowerDevice.MultipleObjectsReturned:
            logger.error(
                "Multiple Remote Power Devices with id %s, aborting", self._device_id
            )
        except Exception as e:
            logger.exception(e)
        finally:
            logger.info("--- Cobbler deployment finished ---")


class SyncCobblerDHCP(Task):
    def __init__(self, domain_id: int) -> None:
        self._domain_id = domain_id

    def execute(self) -> None:
        try:
            domain = Domain.objects.get(pk=self._domain_id)
            if not domain.cobbler_server:
                logger.info(
                    "Domain '%s' has no Cobbler server... aborting", domain.name
                )
                return
            # Fake machine since "sync_dhcp" works without touching it
            cobbler_server_obj = CobblerServer(domain)
            cobbler_server_obj.sync_dhcp()
        except Domain.DoesNotExist:
            logger.error("No Domain with id %s, aborting", self._domain_id)
        except Domain.MultipleObjectsReturned:
            logger.error("Multiple Domains with id %s, aborting", self._domain_id)
