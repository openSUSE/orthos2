import datetime
import ipaddress
import logging
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Tuple

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from orthos2.data.models.netboxorthoscomparision import (
    NetboxOrthosComparisionResult,
    NetboxOrthosComparisionRun,
)
from orthos2.data.validators import validate_mac_address
from orthos2.utils.netbox import Netbox

if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager

    from orthos2.types import (
        MandatoryRemotePowerTypeForeignKey,
        OptionalDateTimeField,
        OptionalEnclosureForeignKey,
        OptionalMachineForeignKey,
    )

logger = logging.getLogger("models")


class BMC(models.Model):
    class StatusIP:
        """
        Mirror `orthos2.data.models.machine.Machine.StatusIP`.

        The integer values are the same, so the values stored here remain comparable against
        `Machine.StatusIP.*`. Duplicated instead of imported because `machine.py` already imports `BMC`,
        so importing `Machine` here would create a circular import.
        """

        UNREACHABLE = 0
        REACHABLE = 1
        CONFIRMED = 2
        MAC_MISMATCH = 3
        ADDRESS_MISMATCH = 4
        NO_ADDRESS = 5
        AF_DISABLED = 6

        CHOICE = (
            (UNREACHABLE, "unreachable"),
            (REACHABLE, "reachable"),
            (CONFIRMED, "confirmed"),
            (MAC_MISMATCH, "MAC mismatch"),
            (ADDRESS_MISMATCH, "address mismatch"),
            (NO_ADDRESS, "no address assigned"),
            (AF_DISABLED, "address-family disabled"),
        )

    username: "models.CharField[str, str]" = models.CharField(
        max_length=256,
        blank=True,
    )
    password: "models.CharField[str, str]" = models.CharField(
        max_length=256,
        blank=True,
    )
    fqdn: "models.CharField[str, str]" = models.CharField(max_length=256, unique=True)
    mac: "models.CharField[str, str]" = models.CharField(
        max_length=17,
        unique=True,
        validators=[validate_mac_address],
    )

    machine_id: Optional[int]
    machine: "OptionalMachineForeignKey" = models.ForeignKey(
        "data.Machine",
        on_delete=models.CASCADE,
        related_name="bmcs",
        null=True,
        blank=True,
    )

    enclosure_id: Optional[int]
    enclosure: "OptionalEnclosureForeignKey" = models.ForeignKey(
        "data.Enclosure",
        on_delete=models.CASCADE,
        related_name="bmcs",
        null=True,
        blank=True,
    )

    primary: "models.BooleanField[bool, bool]" = models.BooleanField(
        "Primary",
        default=False,
        help_text="The primary BMC is used for remote power and the serial console."
        " The first BMC of a machine becomes the primary BMC automatically.",
    )

    fence_agent: "MandatoryRemotePowerTypeForeignKey" = models.ForeignKey(
        "data.RemotePowerType",
        on_delete=models.CASCADE,
        verbose_name="Fence agent",
        help_text="Fence agent for remote power control",
        limit_choices_to={"device": "bmc"},
    )

    ip_address_v4: "models.GenericIPAddressField[Optional[str], Optional[str]]" = (
        models.GenericIPAddressField(
            protocol="IPv4",
            blank=True,
            unique=True,
            null=True,
            verbose_name="IPv4 address",
            help_text="IPv4 address",
        )
    )

    ip_address_v6: "models.GenericIPAddressField[Optional[str], Optional[str]]" = (
        models.GenericIPAddressField(
            protocol="IPv6",
            blank=True,
            unique=True,
            null=True,
            verbose_name="IPv6 address",
            help_text="IPv6 address",
        )
    )

    netbox_last_fetch_attempt: "OptionalDateTimeField" = models.DateTimeField(
        "NetBox Last Fetched at",
        null=True,
        blank=True,
    )

    status_ipv4: "models.SmallIntegerField[int, int]" = models.SmallIntegerField(
        "Status IPv4",
        choices=StatusIP.CHOICE,
        editable=False,
        default=StatusIP.UNREACHABLE,
        help_text="Does this IPv4 address respond to ping?",
    )

    status_ipv6: "models.SmallIntegerField[int, int]" = models.SmallIntegerField(
        "Status IPv6",
        choices=StatusIP.CHOICE,
        editable=False,
        default=StatusIP.UNREACHABLE,
        help_text="Does this IPv6 address respond to ping?",
    )

    last_check: "models.DateTimeField[datetime.datetime, datetime.datetime]" = (
        models.DateTimeField(
            "Checked at",
            editable=False,
            default=datetime.datetime(
                year=2016,
                month=1,
                day=1,
                hour=10,
                minute=0,
                second=00,
                tzinfo=datetime.timezone.utc,
            ),
        )
    )

    netboxorthoscomparisionruns: "RelatedManager[NetboxOrthosComparisionRun]"

    class Meta:  # type: ignore
        constraints = [
            models.UniqueConstraint(
                fields=["machine"],
                condition=models.Q(primary=True),
                name="data_bmc_unique_primary_per_machine",
            ),
            models.UniqueConstraint(
                fields=["enclosure"],
                condition=models.Q(primary=True),
                name="data_bmc_unique_primary_per_enclosure",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(machine__isnull=False, enclosure__isnull=True)
                    | models.Q(machine__isnull=True, enclosure__isnull=False)
                ),
                name="data_bmc_exactly_one_owner",
            ),
        ]

    # Attributes that Cobbler uses for the BMC interface or the dedicated system of a shared BMC.
    INTERFACE_FIELDS: Tuple[str, ...] = (
        "machine_id",
        "enclosure_id",
        "primary",
        "mac",
        "fqdn",
        "ip_address_v4",
        "ip_address_v6",
    )
    # Attributes that Cobbler uses for the power management of the machine that owns the BMC.
    POWER_FIELDS: Tuple[str, ...] = ("username", "password", "fence_agent_id")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """
        Record the values that Cobbler uses, so that changes can be detected after saving the BMC.
        """
        super().__init__(*args, **kwargs)
        self._original_values = self._tracked_values() if self.pk is not None else {}

    def _tracked_values(self) -> Dict[str, Any]:
        """
        Return the current values of the attributes that Cobbler uses.

        Only reads the loaded values, so deferred fields are never fetched from the database.
        """
        return {
            name: self.__dict__.get(name)
            for name in (*self.INTERFACE_FIELDS, *self.POWER_FIELDS)
        }

    def changed_fields(self) -> Set[str]:
        """
        Return the attributes that Cobbler uses and that changed since the BMC was loaded or last saved.

        All of them are returned for a BMC that was neither loaded from the database nor saved before.
        """
        return {
            name
            for name, value in self._tracked_values().items()
            if name not in self._original_values or self._original_values[name] != value
        }

    @property
    def original_owner(self) -> Tuple[Optional[int], Optional[int]]:
        """
        Return the IDs of the owning machine and enclosure before the current save, both None if unsaved.
        """
        return (
            self._original_values.get("machine_id"),
            self._original_values.get("enclosure_id"),
        )

    @property
    def owner_is_enclosure(self) -> bool:
        """
        Return whether the BMC belongs to an enclosure instead of a machine.
        """
        return self.enclosure_id is not None

    def sibling_bmcs(self) -> "models.QuerySet[BMC]":
        """
        Return the BMCs of the same owner, including this one.
        """
        if self.enclosure_id is not None:
            return BMC.objects.filter(enclosure_id=self.enclosure_id)
        return BMC.objects.filter(machine_id=self.machine_id)  # type: ignore[misc]

    def netbox_owner_id(self) -> int:
        """
        Return the NetBox ID of the device of the owner, 0 if the owner is not linked to NetBox.
        """
        if self.enclosure is not None:
            return self.enclosure.netbox_id
        if self.machine is not None:
            return self.machine.netbox_id
        return 0

    def _owner_is_virtual(self) -> bool:
        """
        Return whether the NetBox device of the owner is a virtual machine.
        """
        if self.enclosure is not None:
            return self.enclosure.is_virtual
        if self.machine is not None:
            return self.machine.system.virtual
        return False

    def netbox_owner_record(self) -> Optional[Dict[str, Any]]:
        """
        Fetch the NetBox record of the device of the owner (the machine or the enclosure).

        :returns: None in case the record cannot be retrieved.
        """
        owner = self.enclosure if self.enclosure is not None else self.machine
        if owner is None:
            return None
        return owner.fetch_netbox_record()

    def netbox_owner_interfaces(self) -> List[Dict[str, Any]]:
        """
        Fetch the interfaces of the NetBox device of the owner that can be BMCs.

        These are the management interfaces of a device, or all interfaces of a virtual machine.
        """
        netbox_api = Netbox.get_instance()
        if self._owner_is_virtual():
            return netbox_api.check_vm_interface_by_id(self.netbox_owner_id())
        return netbox_api.check_interface_mgmt_by_id(self.netbox_owner_id())

    def natural_key(self) -> str:
        return self.fqdn

    def __str__(self) -> str:
        return self.fqdn

    def fetch_netbox_record(self) -> Dict[str, Any]:
        """
        Fetch the NetBox management interface of this BMC from the NetBox device of its owner.

        This will attempt to search either the Virtual Machine
        or DCIM endpoint, depending on the System type of the owning machine.

        :returns: An empty dict in case no network interface could be found in NetBox that matches the MAC of this
                  interface.
        """
        netbox_interface = {}
        for interface in self.netbox_owner_interfaces():
            if interface.get("primary_mac_address") is None:
                continue
            if interface.get("primary_mac_address", {}).get("display", "") == self.mac:
                netbox_interface = interface
                break
        return netbox_interface

    def fetch_netbox_ips(self, interface_id: int) -> List[Dict[str, Any]]:
        """
        Fetch the IPs that are assigned to a given network interface in NetBox.
        """
        netbox_api = Netbox.get_instance()
        if self._owner_is_virtual():
            return netbox_api.check_ip_by_vm_interface(interface_id)
        else:
            return netbox_api.check_ip_by_interface(interface_id)

    def compare_netbox(self) -> None:
        """
        Compare the current data in the database of Orthos 2 with the data from NetBox.
        """
        if self.netbox_owner_id() == 0:
            logger.debug("Skipping comparision because NetBox ID is 0.")
            return

        run_uuid = uuid.uuid4()
        run_obj = NetboxOrthosComparisionRun(
            run_id=run_uuid,
            compare_timestamp=datetime.datetime.now(tz=timezone.get_current_timezone()),
            object_type=NetboxOrthosComparisionRun.NetboxOrthosComparisionItemTypes.BMC,
            object_bmc=self,
        )
        run_obj.save()

        netbox_machine = self.netbox_owner_record()
        if netbox_machine is None:
            return
        netbox_interface = self.fetch_netbox_record()
        if len(netbox_interface.keys()) == 0:
            logger.warning(
                "Interface with MAC %s could not be found in NetBox.", self.mac
            )
            return

        # FIXME: A single interface can have any number of IPs (both v4 and v6)
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="mac_address",
            orthos_result=self.mac,
            netbox_result=netbox_interface.get("primary_mac_address", {}).get(
                "display", "None"
            ),
        ).save()
        ips = self.fetch_netbox_ips(netbox_interface.get("id"))  # type: ignore
        if len(ips) == 0:
            logger.debug("No IPs assigned to this interface in NetBox.")
            return
        if len(ips) > 2:
            logger.warning("Too many IPs assigned to this interface in NetBox.")
            return

        # OOB IP
        machine_primary_oob = netbox_machine.get("oob_ip", "<not set>")
        # Virtual machines don't have out-of-band IPs and the out-of-band IP of NetBox is a property of a machine
        if not self._owner_is_virtual() and self.machine is not None:
            NetboxOrthosComparisionResult(
                run_id=run_obj,
                property_name="NetBox Out-Of-Band IP set?",
                orthos_result="True",
                netbox_result=str((machine_primary_oob != "")),
            ).save()
        # IPs
        for ip in ips:
            ip_obj = ipaddress.ip_network(ip.get("display"))  # type: ignore
            NetboxOrthosComparisionResult(
                run_id=run_obj,
                property_name="fqdn (IPv%s)" % ip_obj.version,
                orthos_result=self.fqdn,
                netbox_result=ip.get("dns_name", "<not set>"),
            ).save()
            if ip_obj.version == 4:
                NetboxOrthosComparisionResult(
                    run_id=run_obj,
                    property_name="ip_address_v4",
                    orthos_result=self.ip_address_v4 or "<not set>",
                    netbox_result=str(ip_obj).split("/", 1)[0],
                ).save()
            if ip_obj.version == 6:
                NetboxOrthosComparisionResult(
                    run_id=run_obj,
                    property_name="ip_address_v6",
                    orthos_result=self.ip_address_v6 or "<not set>",
                    netbox_result=str(ip_obj).split("/", 1)[0],
                ).save()
        # TODO: Machine
        # TODO: Ethernet Type

    def fetch_netbox(self) -> None:
        """
        Fetch information from Netbox.
        """
        if self.netbox_owner_id() == 0:
            logger.debug("Skipping fetching from NetBox because NetBox ID is 0.")
            return

        self.netbox_last_fetch_attempt = datetime.datetime.now(
            tz=timezone.get_current_timezone()
        )
        self.save()
        netbox_interface = self.fetch_netbox_record()
        if len(netbox_interface.keys()) == 0:
            logger.warning(
                "Interface with MAC %s could not be found in NetBox.", self.mac
            )
            return
        ips = self.fetch_netbox_ips(netbox_interface.get("id"))  # type: ignore
        if len(ips) == 0:
            logger.debug("No IPs assigned to this interface in NetBox.")
            return
        if len(ips) > 2:
            logger.warning("Too many IPs assigned to this interface in NetBox.")
            return

        ip_address_v4 = None
        ip_address_v6 = None
        for ip in ips:
            # The bare address, as the database returns it and as the NetBox import stores it.
            ip_obj = ipaddress.ip_interface(ip.get("display")).ip  # type: ignore
            if ip_obj.version == 4:
                ip_address_v4 = str(ip_obj)
            if ip_obj.version == 6:
                ip_address_v6 = str(ip_obj)
        self.ip_address_v4 = ip_address_v4
        self.ip_address_v6 = ip_address_v6
        self.save()

    def clean(self) -> None:
        """
        Validate the owner, credentials, network membership and cross-model uniqueness.
        """
        if (self.machine_id is None) == (self.enclosure_id is None):
            raise ValidationError("A BMC belongs to either a machine or an enclosure.")
        self.clean_content()

    def clean_content(self) -> None:
        """
        Validate credentials, network membership and cross-model uniqueness, but not the owner.
        """
        # The username is optional: some BMCs (e.g. the IPMI of IBM Power ASMI) only use a password.
        if self.username and not self.password:
            raise ValidationError("Username also needs a password!")

        from orthos2.data.models.networkinterface import NetworkInterface

        if NetworkInterface.objects.filter(mac_address=self.mac).exists():
            raise ValidationError(
                "MAC address '{}' is already in use by a network interface!".format(
                    self.mac
                )
            )
        if (
            self.ip_address_v4
            and NetworkInterface.objects.filter(
                ip_address_v4=self.ip_address_v4
            ).exists()
        ):
            raise ValidationError(
                "IPv4 address '{}' is already in use by a network interface!".format(
                    self.ip_address_v4
                )
            )
        if (
            self.ip_address_v6
            and NetworkInterface.objects.filter(
                ip_address_v6=self.ip_address_v6
            ).exists()
        ):
            raise ValidationError(
                "IPv6 address '{}' is already in use by a network interface!".format(
                    self.ip_address_v6
                )
            )

        if (
            (self.ip_address_v4 or self.ip_address_v6)
            and self.machine_id is not None
            and self.machine is not None
            and not self.machine.administrative
        ):
            from orthos2.data.models.domain import Domain
            from orthos2.utils.misc import get_domain

            try:
                bmc_domain = Domain.objects.get(name=get_domain(self.fqdn))
            except Domain.DoesNotExist:
                return

            bmc_network_v4 = ipaddress.ip_network(
                f"{bmc_domain.ip_v4}/{bmc_domain.subnet_mask_v4}", strict=False
            )
            bmc_network_v6 = ipaddress.ip_network(
                f"{bmc_domain.ip_v6}/{bmc_domain.subnet_mask_v6}", strict=False
            )
            if (
                self.ip_address_v4
                and ipaddress.ip_address(self.ip_address_v4) not in bmc_network_v4
            ):
                raise ValidationError("IPv4 address is not in the chosen network!")
            if (
                self.ip_address_v6
                and ipaddress.ip_address(self.ip_address_v6) not in bmc_network_v6
            ):
                raise ValidationError("IPv6 address is not in the chosen network!")

    def save(self, *args: Any, **kwargs: Any) -> None:
        """
        Save the BMC and keep exactly one primary BMC per owner (machine or enclosure).

        A BMC that is saved as primary demotes the previous primary BMC of its owner. A BMC that is saved as
        non-primary becomes primary anyway if the owner has no other primary BMC, so the first BMC of an owner is
        always the primary one and the primary BMC can't be demoted without promoting another one.
        """
        with transaction.atomic():
            other_primaries = (
                self.sibling_bmcs().filter(primary=True).exclude(pk=self.pk)
            )
            if self.primary:
                other_primaries.update(primary=False)
            elif not other_primaries.exists():
                self.primary = True
                update_fields = kwargs.get("update_fields")
                if update_fields is not None and "primary" not in update_fields:
                    kwargs["update_fields"] = [*update_fields, "primary"]
            super().save(*args, **kwargs)
        self._original_values = self._tracked_values()
        if self.machine is None:
            return
        if self.machine.bmc_allowed() and not self.machine.has_remotepower():
            from orthos2.data.models.remotepower import RemotePower

            RemotePower(machine=self.machine).save()

    def make_primary(self) -> None:
        """
        Make this BMC the primary BMC of its owner and demote the previous primary BMC.
        """
        self.primary = True
        self.save()
