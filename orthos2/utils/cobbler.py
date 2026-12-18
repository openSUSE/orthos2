"""
Utility module that wraps functionality that is related to Cobbler.

This is assuming that the used Cobbler server
has version 4.0.0 or newer.
"""

import enum
import logging
import re
import time
import xmlrpc.client  # nosec: B411
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Concatenate,
    Dict,
    Iterable,
    List,
    Optional,
    ParamSpec,
    Set,
    Tuple,
    TypeVar,
)

from django.template import Context, Template

from orthos2.utils.bmc import bmc_users, is_shared
from orthos2.utils.misc import get_hostname

if TYPE_CHECKING:
    from orthos2.data.models import BMC, Domain, Machine, RemotePowerDevice

logger = logging.getLogger("utils")

SHARED_BMC_COMMENT = "Shared BMC managed by Orthos 2"
"""
Comment of the dedicated Cobbler systems of shared BMCs. Only systems with exactly this comment are removed again.
"""


class CobblerSaveModes(enum.Enum):
    SKIP = ""
    """
    This mode skips saving the item.
    """
    NEW = "new"
    """
    This mode saves the item in case it was never added to Cobbler before.
    """
    BYPASS = "bypass"
    """
    This mode saves the item in case it was already added to Cobbler before.
    """


class CobblerException(Exception):
    pass


def get_default_profile(machine: "Machine") -> str:
    default = machine.architecture.default_profile
    if default:
        return default
    raise ValueError(
        "Machine {machine} has no default profile".format(machine=machine.fqdn)
    )


def get_tftp_server(machine: "Machine") -> Optional["Machine"]:
    """
    Return the corresponding tftp server attribute for the DHCP record.

    Machine > Domain
    """
    if machine.tftp_server:
        server = machine.tftp_server
    elif machine.fqdn_domain.tftp_server:
        server = machine.fqdn_domain.tftp_server
    else:
        server = None
    return server


def get_next_server_addresses(machine: "Machine") -> Tuple[str, str]:
    """
    Return the (IPv4, IPv6) next server addresses for the DHCP record, empty strings if unset.

    Per address family: reservation override > Machine TFTP server > Domain TFTP server
    """
    tftp_server = get_tftp_server(machine)
    v4 = machine.reserved_next_server_v4 or (
        tftp_server.ip_address_v4 if tftp_server else None
    )
    v6 = machine.reserved_next_server_v6 or (
        tftp_server.ip_address_v6 if tftp_server else None
    )
    return v4 or "", v6 or ""


def get_filename(machine: "Machine") -> Optional[str]:
    """
    Return the corresponding filename attribute for the DHCP record.

    Machine > Architecture > None
    """
    context = Context({"machine": machine})

    if machine.dhcp_filename:
        filename = machine.dhcp_filename
    elif machine.architecture.dhcp_filename:
        filename = Template(machine.architecture.dhcp_filename).render(context)
    else:
        filename = None

    return filename


P = ParamSpec("P")
R = TypeVar("R")

# Cobbler's background power task retries an unreachable BMC three times with a timeout of about 20 seconds each, and a
# reboot consists of two such operations. Poll generously so that a slow but working task is not cut off.
POWER_TASK_POLL_INTERVAL = 2
POWER_TASK_MAX_WAIT = 300
# Cobbler >=4.0.0 never reports a background task as "running", it stays "notification" until it has finished.
POWER_TASK_FINAL_STATES = ("complete", "failed")


def login_required(
    func: Callable[Concatenate["CobblerServer", P], R],
) -> Callable[Concatenate["CobblerServer", P], R]:
    """
    Decorator to ensure that the user is logged in. This only works for "CobblerServer".
    """

    def wrapper(self: "CobblerServer", *args: P.args, **kwargs: P.kwargs) -> R:
        # noinspection PyProtectedMember
        # type checkers don't support block level disable comments
        if not (
            self._token  # type: ignore[reportPrivateUsage]
            or self._xmlrpc_server.token_check(self._token)  # type: ignore[reportPrivateUsage]
        ):
            # Empty or invalid token.
            self._login()  # type: ignore[reportPrivateUsage]
        return func(self, *args, **kwargs)

    return wrapper


class CobblerServer:
    """
    A short-lived class that will execute a required task related to a machine.

    It should be thrown away after the task has finished.
    """

    def __init__(self, domain: "Domain"):
        """
        Constructor for CobblerServer.

        :param domain: Domain object for the Cobbler server that should be talked to.
        """
        self._domain = domain
        cobbler_server = self._domain.cobbler_server
        if not cobbler_server:
            raise ValueError(
                f'Cobbler Server not configured for domain "{self._domain.name}"!'
            )
        self._cobbler_server = cobbler_server
        self._xmlrpc_server = xmlrpc.client.Server(
            f"http://{self._cobbler_server.fqdn}/cobbler_api"
        )
        # We ignore this line because this is just the initial value so the variable is not None.
        self._token = ""  # nosec B105

    def deploy_machines(self, machines: Iterable["Machine"]) -> None:
        """
        Deploy or update all machines of a single Cobbler server.

        A machine that can't be written is logged and skipped, so it doesn't keep the other machines from being
        written.
        """
        for machine in machines:
            # A Cobbler server can serve several domains.
            if self._cobbler_server.pk != machine.fqdn_domain.cobbler_server_id:
                logger.warning(
                    'Skipping machine "%s" since it isn\'t served by the Cobbler server "%s"!',
                    machine.fqdn,
                    self._cobbler_server.fqdn,
                )
                continue
            try:
                self.update_or_add(machine)
            except xmlrpc.client.Fault as fault:
                logger.error(
                    "Deploying of machine %s failed with the following error: %s",
                    machine.fqdn,
                    fault.faultString,
                    exc_info=fault,
                )
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("Deploying of machine %s failed", machine.fqdn)

    def deploy_remotepowerdevices(self, devices: Iterable["RemotePowerDevice"]) -> None:
        """
        Deploy or update all Remote Power Devices of a single Cobbler server.
        """
        for device in devices:
            if self._domain.pk != device.domain.pk:
                logger.warning(
                    'Skipping remote power device "%s" since it doesn\'t belong to the domain of the Cobbler '
                    'server "%s"!',
                    device.fqdn,
                    self._domain.name,
                )
                continue
            try:
                if not self.remotepowerdevice_deployed(device):
                    self.add_remote_power_device(device, CobblerSaveModes.NEW)
                else:
                    self.add_remote_power_device(device, CobblerSaveModes.BYPASS)
            except xmlrpc.client.Fault as fault:
                logger.error(
                    "Deploying of remote power device %s failed with the following error: %s",
                    device.fqdn,
                    fault.faultString,
                    exc_info=fault,
                )
            except CobblerException as error:
                logger.error(
                    "Deploying of remote power device %s failed: %s",
                    device.fqdn,
                    error,
                    exc_info=error,
                )

    def _login(self) -> None:
        try:
            token = self._xmlrpc_server.login(
                self._domain.cobbler_server_username,
                self._domain.cobbler_server_password,
            )
            if isinstance(token, str):
                self._token = token
                return
            raise TypeError("Cobbler server returned incorrect data for token!")
        except (xmlrpc.client.Fault, OSError) as e:
            logger.error("Error logging in to Cobbler!", exc_info=e)

    @login_required
    def add_machine(
        self, machine: "Machine", save: CobblerSaveModes = CobblerSaveModes.SKIP
    ) -> None:
        """
        Add or update a machine. If the machine has a BMC, Remote Power or Serial Console add that as well.

        :param machine: Machine to be added or updated.
        :param save: Whether to save the machine or not.
        """
        old_machine_has_bmc = False
        old_machine_has_remote_power = False
        old_machine_has_serial_console = False
        default_profile = get_default_profile(machine)
        if not default_profile:
            raise CobblerException(
                "could not determine default profile for machine {machine}".format(
                    machine=machine.fqdn
                )
            )
        if not self._xmlrpc_server.has_item("profile", default_profile, self._token):
            raise CobblerException("default profile didn't exist on cobbler server")
        default_profile_uid = self._get_profile_uid(default_profile)
        kernel_options = machine.kernel_options if machine.kernel_options else ""

        if save == CobblerSaveModes.NEW:
            object_id = self._xmlrpc_server.new_system(self._token)
        else:
            object_id = self._xmlrpc_server.get_system_handle(machine.fqdn)
            if not isinstance(object_id, str):
                raise TypeError("Cobbler System ID must be a string!")
            old_machine_dict = self._get_cobbler_datastructure(machine)
            old_machine_has_bmc = (
                len(self._find_bmc_interfaces(object_id, machine.fqdn)) > 0
            )
            if (
                old_machine_dict.get("serial_device", -1) > -1
                and old_machine_dict.get("serial_baud_rate", -1) > -1
            ):
                old_machine_has_serial_console = True
            # Cobbler >=4.0.0 nests power fields under "power".
            if old_machine_dict.get("power", {}).get("type", "") != "":
                old_machine_has_remote_power = True
        if not isinstance(object_id, str):
            raise TypeError("Cobbler System ID must be a string!")
        self._xmlrpc_server.modify_system(
            object_id, ["name"], machine.fqdn, self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["profile"], default_profile_uid, self._token
        )

        self.add_network_interfaces(machine, object_id)
        self._xmlrpc_server.modify_system(
            object_id, ["filename"], get_filename(machine) or "", self._token
        )
        # Cobbler >=4.0.0 nests next_server_v4/v6 under "tftp". Always write both so that an
        # override which ended (e.g. reservation released) is reset to the Cobbler default.
        next_server_v4, next_server_v6 = get_next_server_addresses(machine)
        self._xmlrpc_server.modify_system(
            object_id, ["tftp", "next_server_v4"], next_server_v4, self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["tftp", "next_server_v6"], next_server_v6, self._token
        )
        if old_machine_has_bmc and not machine.has_bmc():
            self.remove_bmc(machine.fqdn, save)
        if machine.has_bmc():
            self.add_bmc(machine, object_id)
        if old_machine_has_remote_power and not machine.has_remotepower():
            self.remove_power_options(object_id, save)
        if machine.has_remotepower():
            self.add_power_options(machine, object_id)
        if old_machine_has_serial_console and not machine.has_serialconsole():
            self.remove_serial_console(object_id, save)
        if machine.has_serialconsole():
            self.add_serial_console(machine, object_id)
        self._xmlrpc_server.modify_system(
            object_id, ["kernel_options"], kernel_options, self._token
        )

        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    def _list_system_interfaces(self, object_id: str) -> List[Dict[str, Any]]:
        """
        Get all network interfaces that are attached to a Cobbler system.

        Interface names are only unique per system in Cobbler >=4.0.0, so interfaces must be looked up through
        the owning system and not through a global name search.

        :param object_id: UID of the Cobbler system object.
        :returns: The interfaces as dictionaries. Empty for systems that were not saved yet.
        """
        interfaces = self._xmlrpc_server.find_network_interface(
            {"system_uid": object_id}, True, False, self._token
        )
        if not isinstance(interfaces, list):
            raise TypeError(
                "Cobbler Server returned incorrect data type for network interface search"
            )
        return [intf for intf in interfaces if isinstance(intf, dict)]

    @staticmethod
    def _split_interfaces(
        interfaces: List[Dict[str, Any]],
        name: str,
        legacy_names: Iterable[str],
        mac: Optional[str],
    ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Pick the existing interface that represents the wanted one and the stale duplicates of it.

        Interfaces that were created by Orthos 2 for Cobbler 3.3.x are named ``default`` or ``<idx>`` while the
        current scheme is ``<fqdn>-default`` or ``<fqdn>-<idx>``. The interface to keep is searched by its current
        name first, then by its legacy names and last by its MAC address. All other interfaces that carry the same
        MAC address or a legacy name are stale duplicates.

        :param interfaces: The interfaces of the system.
        :param name: The current name of the interface.
        :param legacy_names: The names the interface was known under in the past.
        :param mac: The MAC address of the interface.
        :returns: The interface to keep (or None) and the stale duplicates.
        """
        legacy = set(legacy_names)
        normalized_mac = mac.lower() if mac else ""

        def mac_matches(intf: Dict[str, Any]) -> bool:
            return bool(normalized_mac) and (
                str(intf.get("mac_address", "")).lower() == normalized_mac
            )

        kept = next((i for i in interfaces if i.get("name") == name), None)
        if kept is None:
            kept = next((i for i in interfaces if i.get("name") in legacy), None)
        if kept is None:
            kept = next((i for i in interfaces if mac_matches(i)), None)
        if kept is None:
            return None, []
        stale = [
            i
            for i in interfaces
            if i is not kept
            and (i.get("name") == name or i.get("name") in legacy or mac_matches(i))
        ]
        return kept, stale

    def _find_bmc_interfaces(self, object_id: str, fqdn: str) -> List[Dict[str, Any]]:
        """
        Get the BMC interfaces of a Cobbler system, including ones that carry a legacy name.

        :param object_id: UID of the Cobbler system object.
        :param fqdn: FQDN of the machine.
        :returns: The BMC interfaces as dictionaries.
        """
        return [
            intf
            for intf in self._list_system_interfaces(object_id)
            if intf.get("interface_type") == "bmc"
            or str(intf.get("name", "")).endswith("-bmc")
            or re.search(r"-bmc-\d+$", str(intf.get("name", ""))) is not None
            or intf.get("name") in ("bmc", f"{fqdn}-bmc")
        ]

    def _prepare_interface(
        self,
        object_id: str,
        name: str,
        legacy_names: Iterable[str],
        mac: Optional[str],
    ) -> Tuple[str, str]:
        """
        Get the handle of the Cobbler interface that should be written, creating it if it doesn't exist.

        An existing interface (also one with a legacy name, see :meth:`_split_interfaces`) is reused and stale
        duplicates are removed beforehand, so that setting the MAC address doesn't conflict with them.

        :param object_id: UID of the Cobbler system object.
        :param name: The name the interface should have afterwards.
        :param legacy_names: The names the interface was known under in the past.
        :param mac: The MAC address of the interface.
        :returns: The interface handle and the save mode ("new" or "bypass").
        """
        kept, stale = self._split_interfaces(
            self._list_system_interfaces(object_id), name, legacy_names, mac
        )
        for stale_intf in stale:
            logger.warning(
                "Removing stale Cobbler interface %s (%s) of system %s",
                stale_intf.get("name"),
                stale_intf.get("uid"),
                object_id,
            )
            self._xmlrpc_server.remove_network_interface(
                stale_intf.get("uid"), self._token
            )
        if kept is not None:
            return str(kept.get("uid")), "bypass"
        intf_handle = self._xmlrpc_server.new_network_interface(object_id, self._token)
        if not isinstance(intf_handle, str):
            raise TypeError("Cobbler Server returned incorrect data type for interface")
        return intf_handle, "new"

    @login_required
    def add_network_interfaces(
        self,
        machine: "Machine",
        object_id: str,
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Add the network interfaces of the machine to Cobbler.

        :param machine: Machine that should be added or updated.
        :param object_id: UID of the Cobbler system object.
        :param save: Unused; kept for API compatibility.
        """
        for idx, intf in enumerate(machine.networkinterfaces.all()):  # type: ignore
            if not intf.mac_address:
                logger.info(
                    "Skipping machine interface %s because it has no MAC address",
                    machine.fqdn if intf.primary else str(idx),
                )
                continue
            if not intf.ip_address_v4 and not intf.ip_address_v6:
                logger.info(
                    "Skipping machine interface %s because it has neither IPv4 nor IPv6 addresses",
                    machine.fqdn if intf.primary else str(idx),
                )
                continue

            intf_name = (
                f"{machine.fqdn}-default" if intf.primary else f"{machine.fqdn}-{idx}"
            )

            intf_handle, edit_mode = self._prepare_interface(
                object_id,
                intf_name,
                ["default"] if intf.primary else [str(idx)],
                intf.mac_address,
            )

            self._xmlrpc_server.modify_network_interface(
                intf_handle, ["name"], intf_name, self._token
            )
            self._xmlrpc_server.modify_network_interface(
                intf_handle, ["mac_address"], intf.mac_address, self._token
            )
            self._xmlrpc_server.modify_network_interface(
                intf_handle, ["ipv4", "address"], intf.ip_address_v4 or "", self._token
            )
            self._xmlrpc_server.modify_network_interface(
                intf_handle, ["ipv6", "address"], intf.ip_address_v6 or "", self._token
            )
            self._xmlrpc_server.modify_network_interface(
                intf_handle, ["management"], True, self._token
            )

            if intf.primary:
                self._xmlrpc_server.modify_network_interface(
                    intf_handle, ["dns", "name"], machine.fqdn, self._token
                )

            self._xmlrpc_server.save_network_interface(
                intf_handle, True, True, edit_mode, self._token
            )

    @login_required
    def add_bmc(
        self,
        machine: "Machine",
        object_id: str,
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Add the BMCs of the machine to Cobbler, each as a dedicated network interface item.

        These are the effective BMCs of the machine (see :meth:`Machine.effective_bmcs`). An enclosure BMC is only
        written if the machine is its single user on this Cobbler server: a shared BMC is a dedicated system of its own
        (see :meth:`deploy_shared_bmc`), and an inactive machine is no user at all.
        The first BMC is named ``<fqdn>-bmc``, further BMCs ``<fqdn>-bmc-<pk>``. BMC interfaces of the Cobbler system
        that don't belong to any of these BMCs anymore are removed afterwards.

        :param machine: Machine that should be added or updated.
        :param object_id: UID of the Cobbler system object.
        :param save: Unused; kept for API compatibility.
        """
        effective_bmcs = list(machine.effective_bmcs())
        if not effective_bmcs:
            return
        bmcs = [
            bmc
            for bmc in effective_bmcs
            if not bmc.owner_is_enclosure or self._is_single_user(machine, bmc)
        ]
        wanted_names: Set[str] = set()
        # The first BMC is the primary one: it may take over the "<fqdn>-bmc" interface of a former primary BMC.
        for idx, bmc in enumerate(bmcs):
            if idx == 0:
                intf_name = f"{machine.fqdn}-bmc"
                legacy_names = ["bmc", f"{bmc.fqdn}-bmc"]
            else:
                intf_name = f"{machine.fqdn}-bmc-{bmc.pk}"
                legacy_names = []
            self._add_bmc_interface(object_id, bmc, intf_name, legacy_names)
            wanted_names.add(intf_name)
        self._prune_bmc_interfaces(object_id, machine.fqdn, wanted_names)

    def _add_bmc_interface(
        self, object_id: str, bmc: "BMC", intf_name: str, legacy_names: List[str]
    ) -> None:
        """
        Create or update the Cobbler network interface of a single BMC.

        :param object_id: UID of the Cobbler system object.
        :param bmc: The BMC to write.
        :param intf_name: The name of the interface in Cobbler.
        :param legacy_names: The names the interface was known under in the past.
        """
        bmc_handle, edit_mode = self._prepare_interface(
            object_id, intf_name, legacy_names, bmc.mac
        )

        self._xmlrpc_server.modify_network_interface(
            bmc_handle, ["name"], intf_name, self._token
        )
        self._xmlrpc_server.modify_network_interface(
            bmc_handle, ["interface_type"], "bmc", self._token
        )
        self._xmlrpc_server.modify_network_interface(
            bmc_handle, ["mac_address"], bmc.mac, self._token
        )
        self._xmlrpc_server.modify_network_interface(
            bmc_handle, ["dns", "name"], bmc.fqdn, self._token
        )

        ipv4_address = bmc.ip_address_v4
        if ipv4_address is not None:
            self._xmlrpc_server.modify_network_interface(
                bmc_handle, ["ipv4", "address"], ipv4_address, self._token
            )
        ipv6_address = bmc.ip_address_v6
        if ipv6_address is not None:
            self._xmlrpc_server.modify_network_interface(
                bmc_handle, ["ipv6", "address"], ipv6_address, self._token
            )

        self._xmlrpc_server.save_network_interface(
            bmc_handle, True, True, edit_mode, self._token
        )

    def _prune_bmc_interfaces(
        self, object_id: str, fqdn: str, wanted_names: Set[str]
    ) -> None:
        """
        Remove the BMC interfaces of a Cobbler system that don't belong to a BMC in Orthos 2 anymore.

        :param object_id: UID of the Cobbler system object.
        :param fqdn: FQDN of the machine.
        :param wanted_names: The names of the BMC interfaces that should exist.
        """
        for bmc_intf in self._find_bmc_interfaces(object_id, fqdn):
            if bmc_intf.get("name") in wanted_names:
                continue
            logger.info(
                "Removing stale Cobbler BMC interface %s (%s) of system %s",
                bmc_intf.get("name"),
                bmc_intf.get("uid"),
                object_id,
            )
            self._xmlrpc_server.remove_network_interface(
                bmc_intf.get("uid"), self._token
            )

    def _is_single_user(self, machine: "Machine", bmc: "BMC") -> bool:
        """
        Return whether the machine is the only machine of this Cobbler server that uses the BMC.
        """
        users = bmc_users(bmc).get(self._cobbler_server.pk, [])
        return len(users) == 1 and users[0].pk == machine.pk

    def shared_bmcs(self) -> List["BMC"]:
        """
        Return the enclosure BMCs that are shared on this Cobbler server.

        The users are counted across all domains that this Cobbler server serves.
        """
        from orthos2.data.models import BMC, Machine

        enclosure_ids = Machine.active_machines.filter(
            fqdn_domain__cobbler_server_id=self._cobbler_server.pk
        ).values("enclosure_id")
        candidates = BMC.objects.filter(enclosure_id__in=enclosure_ids).order_by("pk")
        return [bmc for bmc in candidates if is_shared(bmc, self._cobbler_server.pk)]

    def _placeholder_image_uid(self) -> Optional[str]:
        """
        Return the UID of the placeholder image for dedicated BMC systems, or None if it is not available.

        The image is named by the server configuration key ``cobbler.bmc.placeholder.image``. Orthos 2 never creates
        it.
        """
        from orthos2.data.models import ServerConfig

        image_name = ServerConfig.get_server_config_manager().by_key(
            "cobbler.bmc.placeholder.image", fallback=""
        )
        if not image_name:
            logger.error(
                'Server configuration "cobbler.bmc.placeholder.image" is empty, shared BMCs can\'t be written to'
                " Cobbler server %s",
                self._cobbler_server.fqdn,
            )
            return None
        image_uid = self._xmlrpc_server.get_image_handle(image_name)
        if not isinstance(image_uid, str) or image_uid in ("", "~"):
            logger.error(
                'Placeholder image "%s" for shared BMCs doesn\'t exist on Cobbler server %s',
                image_name,
                self._cobbler_server.fqdn,
            )
            return None
        return image_uid

    @login_required
    def deploy_shared_bmc(self, bmc: "BMC") -> None:
        """
        Create or update the dedicated Cobbler system of a shared BMC.

        The system is named after the BMC, carries the comment :data:`SHARED_BMC_COMMENT`, has netboot disabled and
        uses the placeholder image. Its only interface is named ``<bmc-fqdn>-bmc``. Without placeholder image the BMC
        is not written at all, never as an interface of one of the machines that use it.

        :param bmc: The shared BMC.
        """
        image_uid = self._placeholder_image_uid()
        if image_uid is None:
            return
        if bmc.fqdn in self.get_machines():
            object_id = self._xmlrpc_server.get_system_handle(bmc.fqdn)
            if not isinstance(object_id, str):
                raise TypeError("Cobbler System ID must be a string!")
            system = self._xmlrpc_server.get_system(
                object_id, False, False, self._token
            )
            if (
                not isinstance(system, dict)
                or system.get("comment") != SHARED_BMC_COMMENT
            ):
                logger.error(
                    'Cobbler system "%s" exists but was not created by Orthos 2 for a shared BMC, not overwriting it',
                    bmc.fqdn,
                )
                return
            save_mode = CobblerSaveModes.BYPASS
        else:
            object_id = self._xmlrpc_server.new_system(self._token)
            if not isinstance(object_id, str):
                raise TypeError("Cobbler System ID must be a string!")
            save_mode = CobblerSaveModes.NEW
        self._xmlrpc_server.modify_system(object_id, ["name"], bmc.fqdn, self._token)
        self._xmlrpc_server.modify_system(object_id, ["image"], image_uid, self._token)
        self._xmlrpc_server.modify_system(
            object_id, ["comment"], SHARED_BMC_COMMENT, self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["netboot_enabled"], False, self._token
        )
        self._add_bmc_interface(object_id, bmc, f"{bmc.fqdn}-bmc", [])
        self._xmlrpc_server.save_system(
            object_id, True, True, save_mode.value, self._token
        )

    @login_required
    def remove_unwanted_shared_bmc_systems(self) -> List[str]:
        """
        Remove the dedicated systems of BMCs that are not shared on this Cobbler server anymore.

        Only systems with exactly the comment :data:`SHARED_BMC_COMMENT` are touched. The wanted systems are taken
        from the database (:meth:`shared_bmcs`), so this also cleans up after BMCs, machines or enclosures that are
        gone already.

        :returns: The names of the removed systems.
        """
        wanted_names = {bmc.fqdn for bmc in self.shared_bmcs()}
        systems = self._xmlrpc_server.find_system(
            {"comment": SHARED_BMC_COMMENT}, True, False, self._token
        )
        if not isinstance(systems, list):
            raise TypeError(
                "Cobbler server returned incorrect data type for searching of systems"
            )
        removed: List[str] = []
        for system in systems:
            if (
                not isinstance(system, dict)
                or system.get("comment") != SHARED_BMC_COMMENT
            ):
                continue
            name = str(system.get("name", ""))
            if not name or name in wanted_names:
                continue
            logger.info(
                "Removing Cobbler system %s of a BMC that is not shared anymore", name
            )
            self.remove_by_name(name)
            removed.append(name)
        return removed

    @login_required
    def strip_enclosure_bmcs_from_inactive_machines(self) -> List[str]:
        """
        Remove the BMC interfaces of inactive machines of this Cobbler server that use enclosure BMCs.

        Inactive machines are no users of enclosure BMCs, but their Cobbler systems may still carry the interface
        from the time they were the single user. Machines with own BMCs are left alone.

        :returns: The names of the systems whose BMC interfaces were removed.
        """
        from orthos2.data.models import Machine

        candidates = list(
            Machine.objects.filter(
                active=False,
                fqdn_domain__cobbler_server_id=self._cobbler_server.pk,
                bmcs__isnull=True,
                enclosure__bmcs__isnull=False,
            )
            .distinct()
            .values_list("fqdn", flat=True)
        )
        if not candidates:
            return []
        deployed = set(self.get_machines())
        stripped: List[str] = []
        for fqdn in candidates:
            if fqdn not in deployed:
                continue
            self.remove_bmc(fqdn)
            stripped.append(fqdn)
        return stripped

    @login_required
    def reconcile_shared_bmcs(self, machines: Iterable["Machine"]) -> List[str]:
        """
        Bring the machines and the dedicated systems of shared BMCs on this Cobbler server up to date.

        Cobbler rejects duplicate MAC addresses, so a BMC must never be an interface of two systems at the same time.
        Therefore, dedicated systems that are not wanted anymore and the enclosure BMC interfaces of inactive machines
        are removed first, then the machines are written (which removes the interfaces of BMCs that became shared)
        and last the dedicated systems of the shared BMCs are written.

        :param machines: The machines to write.
        :returns: The names of the dedicated systems of the BMCs that are shared on this Cobbler server.
        """
        self.remove_unwanted_shared_bmc_systems()
        self.strip_enclosure_bmcs_from_inactive_machines()
        self.deploy_machines(machines)
        shared = self.shared_bmcs()
        names = [bmc.fqdn for bmc in shared]
        for bmc in shared:
            try:
                self.deploy_shared_bmc(bmc)
            except xmlrpc.client.Fault as fault:
                logger.error(
                    "Deploying of shared BMC %s failed with the following error: %s",
                    bmc.fqdn,
                    fault.faultString,
                    exc_info=fault,
                )
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("Deploying of shared BMC %s failed", bmc.fqdn)
        return names

    @login_required
    def add_serial_console(
        self,
        machine: "Machine",
        object_id: str,
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Add the Serial Console of the machine to Cobbler.

        :param machine: Machine that should be added or updated.
        :param object_id: ID of object to be added.
        :param save: Whether to save the machine or not.
        """
        console = machine.serialconsole

        self._xmlrpc_server.modify_system(
            object_id, ["serial_device"], console.kernel_device_num, self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["serial_baud_rate"], console.baud_rate, self._token
        )
        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    @login_required
    def add_power_options(
        self,
        machine: "Machine",
        object_id: str,
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Add the out-of-band power management of the machine to Cobbler.

        :param machine: Machine that should be added or updated.
        :param object_id: ID of object to be added.
        :param save: Whether to save the machine or not.
        """
        remotepower = machine.remotepower
        fence = remotepower.get_remotepower_fence()

        self._xmlrpc_server.modify_system(
            object_id, ["power", "type"], fence.name, self._token
        )

        if fence.identity_file == "":
            username, password = remotepower.get_credentials()
            # Also write an empty user (password-only BMC) to clear a stale username in Cobbler.
            self._xmlrpc_server.modify_system(
                object_id, ["power", "user"], username, self._token
            )
            self._xmlrpc_server.modify_system(
                object_id, ["power", "password"], password, self._token
            )
        else:
            self._xmlrpc_server.modify_system(
                object_id, ["power", "user"], fence.username, self._token
            )
            self._xmlrpc_server.modify_system(
                object_id,
                ["power", "identity_file"],
                fence.identity_file,
                self._token,
            )

        if fence.use_hostname_as_port:
            # The following is ignored since at runtime we will always have a hostname dynamically added.
            self._xmlrpc_server.modify_system(
                object_id, ["power", "id"], get_hostname(machine.hostname), self._token  # type: ignore
            )
        elif fence.use_port:
            # Temporary workaround until fence raritan accepts port as --plug param
            if fence.name == "raritan":
                self._xmlrpc_server.modify_system(
                    object_id,
                    ["power", "id"],
                    f"system1/outlet{remotepower.port}",
                    self._token,
                )
            else:
                self._xmlrpc_server.modify_system(
                    object_id, ["power", "id"], remotepower.port, self._token
                )

        self._xmlrpc_server.modify_system(
            object_id,
            ["power", "address"],
            remotepower.get_power_address(),
            self._token,
        )
        if remotepower.options != "":
            self._xmlrpc_server.modify_system(
                object_id, ["power", "options"], remotepower.options, self._token
            )

        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    @login_required
    def add_remote_power_device(
        self,
        device: "RemotePowerDevice",
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Add a RemotePowerDevice to Cobbler.

        :param device: RemotePowerDevice to be added.
        :param save: Whether to save the machine or update it.
        """
        default_profile = device.architecture.default_profile
        if not default_profile or not self._xmlrpc_server.has_item(
            "profile", default_profile, self._token
        ):
            raise CobblerException(
                f"profile {default_profile} didn't exist on cobbler server"
            )

        if save == CobblerSaveModes.NEW:
            object_id = self._xmlrpc_server.new_system(self._token)
        else:
            object_id = self._xmlrpc_server.get_system_handle(device.fqdn)
        if not isinstance(object_id, str):
            raise TypeError("Cobbler System ID must be a string!")
        self._xmlrpc_server.modify_system(object_id, ["name"], device.fqdn, self._token)
        self._xmlrpc_server.modify_system(
            object_id,
            ["profile"],
            self._get_profile_uid(default_profile),
            self._token,
        )
        self._xmlrpc_server.modify_system(object_id, ["filename"], "", self._token)

        if not device.mac:
            logger.info(
                "Skipping remote power device %s because it has no MAC address",
                device.fqdn,
            )
            return

        if not device.ip_address_v4 and not device.ip_address_v6:
            logger.info(
                "Skipping remote power device %s because it has neither IPv4 nor IPv6 addresses",
                device.fqdn,
            )
            return

        intf_name = f"{device.fqdn}-default"

        intf_handle, edit_mode = self._prepare_interface(
            object_id, intf_name, ["default"], device.mac
        )

        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["name"], intf_name, self._token
        )
        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["mac_address"], device.mac, self._token
        )
        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["ipv4", "address"], device.ip_address_v4 or "", self._token
        )
        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["ipv6", "address"], device.ip_address_v6 or "", self._token
        )
        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["management"], True, self._token
        )
        self._xmlrpc_server.modify_network_interface(
            intf_handle, ["dns", "name"], device.fqdn, self._token
        )
        self._xmlrpc_server.save_network_interface(
            intf_handle, True, True, edit_mode, self._token
        )

        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    @login_required
    def _get_cobbler_datastructure(self, machine: "Machine") -> Dict[str, Any]:
        """
        Get a Cobbler system struct.

        :param machine: Machine that should be retrieved.
        """
        system_handle = self._xmlrpc_server.get_system_handle(machine.fqdn)
        system_dict = self._xmlrpc_server.get_system(
            system_handle, False, False, self._token
        )
        if not isinstance(system_dict, dict):
            raise ValueError(
                "Cobbler Server didn't return a dictionary for system %s" % machine.fqdn
            )
        return system_dict

    @login_required
    def _get_profile_uid(self, profile_name: str) -> str:
        """
        Resolve a Cobbler profile name to its uid.

        System.profile is set by uid, not by name. get_profile_handle() is name-based and
        returns the uid directly.

        :param profile_name: Name of the profile to resolve.
        """
        uid = self._xmlrpc_server.get_profile_handle(profile_name)
        if not isinstance(uid, str):
            raise TypeError(
                "Cobbler Server returned incorrect data type for profile uid"
            )
        return uid

    @login_required
    def set_netboot_state(
        self,
        machine: "Machine",
        netboot_state: bool,
        save: CobblerSaveModes = CobblerSaveModes.SKIP,
    ) -> None:
        """
        Enable or disable the netboot state.

        :param machine: Machine that should be enabled/disabled.
        :param netboot_state: Whether to enable or disable the netboot state.
        :param save: Whether to save the machine or not.
        """
        system_handle = self._xmlrpc_server.get_system_handle(machine.fqdn)
        self._xmlrpc_server.modify_system(
            system_handle, ["netboot_enabled"], netboot_state, self._token
        )
        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                system_handle, True, True, save.value, self._token
            )

    @login_required
    def machine_deployed(self, machine: "Machine") -> bool:
        """
        Method to signal if a machine has been deployed.

        :returns: True in case the machine is present by its FQDN in Cobbler, otherwise False.
        """
        has_item = self._xmlrpc_server.has_item("system", machine.fqdn, self._token)
        if not isinstance(has_item, bool):
            raise TypeError(
                'Return value if machine "%s" is deployed must be of type bool!'
                % machine.fqdn
            )
        return has_item

    @login_required
    def remotepowerdevice_deployed(self, device: "RemotePowerDevice") -> bool:
        """
        Method to signal if a machine has been deployed.

        :returns: True in case the machine is present by its FQDN in Cobbler, otherwise False.
        """
        has_item = self._xmlrpc_server.has_item("system", device.fqdn, self._token)
        if not isinstance(has_item, bool):
            raise TypeError(
                'Return value if machine "%s" is deployed must be of type bool!'
                % device.fqdn
            )
        return has_item

    def update_or_add(self, machine: "Machine") -> None:
        """
        Add or update a given machine to a Cobbler server.

        :machine: The machine to be added or updated.
        """
        if machine.fqdn in self.get_machines():
            self.add_machine(machine, save=CobblerSaveModes.BYPASS)
        else:
            self.add_machine(machine, save=CobblerSaveModes.NEW)

    @login_required
    def remove(self, machine: "Machine") -> None:
        """
        Remove a given machine from a Cobbler server.

        :param machine: Machine to be removed.
        """
        if not self.is_running():
            raise CobblerException(
                "Cobbler server is not running: {}".format(self._cobbler_server.fqdn)
            )
        try:
            # remove_system() needs the uid handle. For an unknown system the handle doesn't
            # resolve and remove_system() returns False instead of raising.
            system_handle = self._xmlrpc_server.get_system_handle(machine.fqdn)
            # recursive=True: Cobbler >=4.0.0 refuses to orphan a system's network interfaces.
            self._xmlrpc_server.remove_system(system_handle, self._token, True)
        except xmlrpc.client.Fault as xmlrpc_fault:
            logging.error(
                'Removing %s failed with "%s"',
                machine.fqdn,
                xmlrpc_fault.faultString,
            )

    @login_required
    def remove_by_name(self, fqdn: str) -> None:
        """
        Remove a machine from a Cobbler server by FQDN.

        :param fqdn: FQDN of machine to be removed.
        """
        if not self.is_running():
            raise CobblerException(
                "Cobbler server is not running: {}".format(self._cobbler_server.fqdn)
            )
        try:
            # See remove(): needs the uid handle and recursive=True.
            system_handle = self._xmlrpc_server.get_system_handle(fqdn)
            self._xmlrpc_server.remove_system(system_handle, self._token, True)
        except xmlrpc.client.Fault as xmlrpc_fault:
            logging.error(
                'Removing %s failed with "%s"', fqdn, xmlrpc_fault.faultString
            )

    def prune_stale(self, orthos_fqdns: set[str], dry_run: bool = True) -> list[str]:
        """
        Prune stale machines from Cobbler for the server domain.

        :param orthos_fqdns: Set of active Orthos FQDNs for this domain.
        :param dry_run: Whether to only log stale entries instead of removing them.
        :returns: List of stale FQDNs found for this domain.
        """
        cobbler_fqdns = self.get_machines()
        domain_suffix = "." + self._domain.name
        stale = [
            fqdn
            for fqdn in cobbler_fqdns
            if fqdn.endswith(domain_suffix) and fqdn not in orthos_fqdns
        ]

        for fqdn in stale:
            if dry_run:
                logger.info("[DRY-RUN] prune stale machine from Cobbler: %s", fqdn)
            else:
                logger.info("Prune stale machine from Cobbler: %s", fqdn)
                self.remove_by_name(fqdn)

        return stale

    @login_required
    def remove_bmc(
        self, fqdn: str, save: CobblerSaveModes = CobblerSaveModes.SKIP
    ) -> None:
        """
        Remove the BMC network interface from Cobbler.

        :param fqdn: FQDN of the machine whose BMC interface should be removed.
        :param save: Unused; kept for API compatibility.
        """
        system_handle = self._xmlrpc_server.get_system_handle(fqdn)
        if not isinstance(system_handle, str) or system_handle in ("", "~"):
            return
        for bmc_intf in self._find_bmc_interfaces(system_handle, fqdn):
            # remove_network_interface() needs the uid handle, not the name.
            self._xmlrpc_server.remove_network_interface(
                bmc_intf.get("uid"), self._token
            )

    @login_required
    def remove_serial_console(
        self, object_id: str, save: CobblerSaveModes = CobblerSaveModes.SKIP
    ) -> None:
        """
        Remove the options that are representing the serial console kernel options.

        :param object_id: ID of object to be added.
        :param save: Whether to save the machine or not.
        """
        self._xmlrpc_server.modify_system(object_id, ["serial_device"], -1, self._token)
        self._xmlrpc_server.modify_system(
            object_id, ["serial_baud_rate"], -1, self._token
        )
        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    @login_required
    def remove_power_options(
        self, object_id: str, save: CobblerSaveModes = CobblerSaveModes.SKIP
    ) -> None:
        """
        Remove the options that are allowing for remote power operations.

        :param object_id: ID of object to be added.
        :param save: Whether to save the machine or not.
        """
        self._xmlrpc_server.modify_system(object_id, ["power", "type"], "", self._token)
        self._xmlrpc_server.modify_system(object_id, ["power", "user"], "", self._token)
        self._xmlrpc_server.modify_system(
            object_id, ["power", "identity_file"], "", self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["power", "password"], "", self._token
        )
        self._xmlrpc_server.modify_system(object_id, ["power", "id"], "", self._token)
        self._xmlrpc_server.modify_system(
            object_id, ["power", "address"], "", self._token
        )
        self._xmlrpc_server.modify_system(
            object_id, ["power", "options"], "", self._token
        )
        if save != CobblerSaveModes.SKIP:
            self._xmlrpc_server.save_system(
                object_id, True, True, save.value, self._token
            )

    @login_required
    def sync_dhcp(self) -> None:
        """
        Synchronize the DHCP server configuration on the Cobbler server.
        """
        if not self.is_running():
            raise CobblerException(
                "Cobbler server is not running: {}".format(self._cobbler_server.fqdn)
            )
        try:
            self._xmlrpc_server.sync_dhcp(self._token)
        except xmlrpc.client.Fault as xmlrpc_fault:
            logging.error(
                "Dhcp sync on %s failed with exception: %s",
                self._cobbler_server.fqdn,
                xmlrpc_fault,
            )

    def is_running(self) -> bool:
        """
        Check if the Cobbler daemon is running via the cobbler ping command.

        :returns: True if the Cobbler daemon is running, otherwise False.
        """
        try:
            self._xmlrpc_server.ping()
        except (xmlrpc.client.Fault, OSError):
            return False
        return True

    @login_required
    def get_profiles(self, architecture: str) -> List[str]:
        """
        Get all profiles for a given architecture.

        This assumes that the architecture is part of the profile name
        prefix in Cobbler.

        :param architecture: Architecture name.
        """
        found_profiles = self._xmlrpc_server.find_profile(
            {"name": architecture + "*"}, False, False, self._token
        )
        if not isinstance(found_profiles, list):
            raise TypeError(
                'Cobbler server returned incorrect data type for searching of profiles of architecture "%s"'
                % architecture
            )
        return found_profiles

    def get_machines(self) -> List[str]:
        """
        Get the names of all machines. A machine corresponds to a single Cobbler System.
        """
        if not self.is_running():
            raise CobblerException(
                "Cobbler server is not running: {}".format(self._cobbler_server.fqdn)
            )
        item_names = self._xmlrpc_server.get_item_names("system")
        if not isinstance(item_names, list):
            raise TypeError(
                "Cobbler server returned incorrect data type for searching of items of type system"
            )
        return item_names

    @login_required
    def setup(self, machine: "Machine", choice: str) -> None:
        """
        Setup a machine with a given Cobbler profile.

        :machine: Machine to setup.
        :choice: Cobbler profile name.
        """
        logger.info(
            "setup called for %s with %s on cobbler server %s ",
            machine.fqdn,
            choice,
            self._cobbler_server.fqdn,
        )
        object_id = self._xmlrpc_server.get_system_handle(machine.fqdn)
        if choice:
            profile_name = f"{machine.architecture}:{choice}"
            self._xmlrpc_server.modify_system(
                object_id,
                ["profile"],
                self._get_profile_uid(profile_name),
                self._token,
            )

        self.set_netboot_state(machine, True)
        self._xmlrpc_server.save_system(object_id, True, True, "bypass", self._token)

    @login_required
    def powerswitch(self, machine: "Machine", action: str) -> str:
        if not self.is_running():
            raise CobblerException(
                "Cobbler server is not running: {}".format(self._cobbler_server.fqdn)
            )

        logger.debug("powerswitching of %s called with action %s", machine.fqdn, action)
        try:
            # Cobbler >=4.0.0 identifies systems by uid, not by name.
            system_handle = self._xmlrpc_server.get_system_handle(machine.fqdn)
            if not isinstance(system_handle, str):
                raise TypeError(
                    "Cobbler Server returned incorrect data type for system uid"
                )
            background_power_options = {"systems": [system_handle], "power": action}
            task_id = self._xmlrpc_server.background_power_system(
                background_power_options, self._token
            )
            if not isinstance(task_id, str):
                raise TypeError("Background power system returned incorrect data type")
            # The event ID is informational and lets operators find the task on the Cobbler server.
            logger.info(
                "Power action %s for %s started as Cobbler event %s on %s",
                action,
                machine.fqdn,
                task_id,
                self._cobbler_server.fqdn,
            )
            # Wait for a final state instead of for "running": Cobbler >=4.0.0 reports "notification" while the task is
            # active, and reading the event log of an unfinished task yields no usable result.
            waited = 0
            while self.__get_task_status(task_id) not in POWER_TASK_FINAL_STATES:
                if waited >= POWER_TASK_MAX_WAIT:
                    raise CobblerException(
                        "Power task {task} for {machine} did not finish within {seconds} seconds on {server}".format(
                            task=task_id,
                            machine=machine.fqdn,
                            seconds=POWER_TASK_MAX_WAIT,
                            server=self._cobbler_server.fqdn,
                        )
                    )
                logger.debug("Waiting for power task to finish (%s seconds)", waited)
                time.sleep(POWER_TASK_POLL_INTERVAL)
                waited += POWER_TASK_POLL_INTERVAL
            event_log = self._xmlrpc_server.get_event_log(task_id)
            if not isinstance(event_log, str):
                raise TypeError(
                    "Cobbler Server returned incorrect data type for event log"
                )
            return event_log
        except xmlrpc.client.Fault as xmlrpc_fault:
            logger.warning(
                "Powerswitching of %s with %s failed on %s",
                machine.fqdn,
                action,
                self._cobbler_server.fqdn,
            )
            raise CobblerException(
                "Powerswitching of {machine} with {command} failed on {server} with {error}".format(
                    machine=machine.fqdn,
                    command=action,
                    server=self._cobbler_server.fqdn,
                    error=xmlrpc_fault.faultString,
                )
            ) from xmlrpc_fault

    def __get_task_status(self, event_id: str) -> str:
        """
        Wrapper method to have a type safe way to check the event status.

        :param event_id: The event ID to query the API for.
        :returns: A normalized version of the current event status.
        """
        event_result_obj = self._xmlrpc_server.get_task_status(event_id)
        if not isinstance(event_result_obj, list):
            raise TypeError(
                "Cobbler server returned incorrect data type for event result"
            )
        event_status = event_result_obj[2]
        if not isinstance(event_status, str):
            raise TypeError(
                "Cobbler Server returned incorrect data type for event status"
            )
        return event_status
