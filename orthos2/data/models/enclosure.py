import datetime
import logging
import uuid
from typing import TYPE_CHECKING, Any, Dict, Optional, Tuple

from django.db import models
from django.db.models import QuerySet
from django.utils import timezone
from requests import HTTPError

from orthos2.data.models.devicetype import DeviceType
from orthos2.data.models.netboxorthoscomparision import (
    NetboxOrthosComparisionResult,
    NetboxOrthosComparisionRun,
)
from orthos2.utils.netbox import Netbox
from orthos2.utils.netbox_bmc import import_netbox_bmcs

if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager

    from orthos2.data.models.bmc import BMC
    from orthos2.data.models.machine import Machine
    from orthos2.types import OptionalDateTimeField, OptionalDeviceTypeForeignKey

logger = logging.getLogger("models")


class RootEnclosureManager(models.Manager["Enclosure"]):
    def get_queryset(self) -> QuerySet["Enclosure"]:
        """Exclude all inactive enclosures."""
        queryset = super(RootEnclosureManager, self).get_queryset()

        return queryset.all()


class Enclosure(models.Model):
    class Manager(models.Manager["Enclosure"]):
        def get_by_natural_key(self, name: str) -> "Enclosure":
            return self.get(name=name)

    name: "models.CharField[str, str]" = models.CharField(
        max_length=200,
        help_text="The name given to the enclosure.",
        blank=False,
        unique=True,
    )

    device_type: "OptionalDeviceTypeForeignKey" = models.ForeignKey(
        DeviceType,
        help_text="The Device Type of the Enclosure",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        limit_choices_to={"is_cartridge": False},
    )

    description: "models.CharField[str, str]" = models.CharField(
        help_text="Description of the Enclosure.",
        max_length=512,
        blank=True,
    )

    machine_set: models.Manager["Machine"]
    bmcs: "RelatedManager[BMC]"

    netbox_id: "models.PositiveIntegerField[int, int]" = models.PositiveIntegerField(
        verbose_name="NetBox ID",
        help_text="The ID that NetBox gives to the object.",
        default=0,
    )

    netbox_last_fetch_attempt: "OptionalDateTimeField" = models.DateTimeField(
        "NetBox Last Fetched at",
        null=True,
        blank=True,
    )

    location_site: "models.CharField[str, str]" = models.CharField(
        help_text="The physical location.",
        max_length=512,
        default="<not set>",
    )

    location_room: "models.CharField[str, str]" = models.CharField(
        max_length=512,
        default="<not set>",
    )

    location_rack: "models.CharField[str, str]" = models.CharField(
        max_length=512,
        default="<not set>",
    )

    location_rack_position: "models.CharField[str, str]" = models.CharField(
        max_length=512,
        default="<not set>",
    )

    is_virtual: "models.BooleanField[bool, bool]" = models.BooleanField(
        "Is Virtual?",
        default=False,
        help_text="Is the Enclosure a Virtual Machine or Device in NetBox?",
    )

    netboxorthoscomparisionruns: "RelatedManager[NetboxOrthosComparisionRun]"
    objects = Manager()
    api = RootEnclosureManager()

    def natural_key(self) -> Tuple[str]:
        return (self.name,)

    def __str__(self) -> str:
        return self.name

    def get_machines(self) -> QuerySet["Machine"]:
        return self.machine_set.all()

    def get_virtual_machines(self) -> QuerySet["Machine"]:
        """Return all virtual machines (systems) of the enclosure."""
        return self.get_machines().filter(system__virtual=True)

    def get_non_virtual_machines(self) -> QuerySet["Machine"]:
        """
        Return all non-virtual machines (systems) of the enclosure.

        The following systems are excluded:
            RemotePower,
            BMC
        """
        machines = self.get_machines().filter(system__virtual=False)
        return machines

    def fetch_netbox_record(self) -> Optional[Dict[str, Any]]:
        """
        Fetch the record of this Machine object.

        This will attempt to search either the DCIM or Virtual Machine
        endpoint of NetBox, depending on the System type of the machine.

        :returns: None in case the record cannot be retrieved. The Dict with the NetBox data otherwhise.
        :raises HTTPError: In case any HTTP code except 200 and 404 is returned.
        """
        netbox_api = Netbox.get_instance()
        # Take any machine as they should be of the system system type
        machine = self.machine_set.first()
        if machine is None:
            logger.info("Cannot fetch record for enclosure without machines.")
            return None
        if self.is_virtual:
            try:
                netbox_machine = netbox_api.fetch_vm(self.netbox_id)
            except HTTPError as e:
                if e.response.status_code == 404:
                    logger.info("Fetching VM from NetBox failed with status 404.")
                    return None
                raise e
        else:
            try:
                netbox_machine = netbox_api.fetch_device(self.netbox_id)
            except HTTPError as e:
                if e.response.status_code == 404:
                    logger.info("Fetching Device from NetBox failed with status 404.")
                    return None
                raise e
        return netbox_machine

    def compare_netbox(self) -> None:
        """
        Compare the current data in the database of Orthos 2 with the data from NetBox.
        """
        if self.netbox_id == 0:
            logger.debug("Skipping comparision because NetBox ID is 0.")
            return

        run_uuid = uuid.uuid4()
        run_obj = NetboxOrthosComparisionRun(
            run_id=run_uuid,
            compare_timestamp=datetime.datetime.now(tz=timezone.get_current_timezone()),
            object_type=NetboxOrthosComparisionRun.NetboxOrthosComparisionItemTypes.ENCLOSURE,
            object_enclosure=self,
        )
        run_obj.save()

        netbox_device = self.fetch_netbox_record()
        if netbox_device is None:
            return

        # Description
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="description",
            orthos_result=self.description or "<not set>",
            netbox_result=netbox_device.get("description", "<not set>"),
        ).save()
        # Location Site
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="location_site",
            orthos_result=self.location_site or "<not set>",
            netbox_result=netbox_device.get("site", {}).get("display", "<not set>"),
        ).save()
        location_obj = netbox_device.get("location")
        # Location Room
        if location_obj is None:
            netbox_location_room_result = "<not set>"
        else:
            netbox_location_room_result = location_obj.get("display", "<not set>")
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="location_room",
            orthos_result=self.location_room or "<not set>",
            netbox_result=netbox_location_room_result,
        ).save()
        rack_obj = netbox_device.get("rack")
        # Location Rack
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="location_rack",
            orthos_result=self.location_rack or "<not set>",
            netbox_result=(
                "<not set>"
                if rack_obj is None
                else rack_obj.get("display", "<not set>")
            ),
        ).save()
        # Location Rack Position
        # TODO: What if the position is not set.
        netbox_location_rack_position_result = netbox_device.get(
            "position", "<not set>"
        )
        if netbox_location_rack_position_result is None:
            # In case the location is unset in NetBox, the result is "<not set>" due to the JSON value being "null".
            netbox_location_rack_position_result = "<not set>"
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="location_rack_position",
            orthos_result=self.location_rack_position or "<not set>",
            netbox_result=netbox_location_rack_position_result,
        ).save()
        # Device Type
        netbox_device_type = netbox_device.get("device_type")
        NetboxOrthosComparisionResult(
            run_id=run_obj,
            property_name="device_type",
            orthos_result=str(self.device_type) if self.device_type else "<not set>",
            netbox_result=(
                "<not set>"
                if netbox_device_type is None
                else netbox_device_type.get("display", "<not set>")
            ),
        ).save()

    def fetch_netbox(self) -> None:
        """
        Fetch all information about a machine from NetBox if the NetBox ID is set.
        """
        if self.netbox_id == 0:
            logger.debug("Skipping fetching from NetBox because NetBox ID is 0.")
            return

        self.netbox_last_fetch_attempt = datetime.datetime.now(
            tz=timezone.get_current_timezone()
        )
        self.save()
        netbox_device = self.fetch_netbox_record()
        if netbox_device is None:
            return

        # Reset fields
        self.comment = ""
        self.location_site = "<not set>"
        self.location_room = "<not set>"
        self.location_rack = "<not set>"
        self.location_rack_position = "<not set>"
        # Description
        self.comment = netbox_device.get("description", "")
        # Location
        self.location_site = netbox_device.get("site", {}).get("display", "<not set>")
        location_obj = netbox_device.get("location", {})
        if location_obj is not None:
            # When no location is available, then the JSON value is "null" --> Python "None"
            self.location_room = location_obj.get("display", "<not set>")
        rack_obj = netbox_device.get("rack", {})
        if rack_obj is not None:
            # Unracked devices may have no rack object, then the JSON value is "null" --> Python "None"
            self.location_rack = rack_obj.get("display", "<not set>")
        location_rack_position = netbox_device.get("position", "<not set>")
        if location_rack_position is not None:
            # When no rack position is set, then the JSON value is "null" --> Python "None"
            self.location_rack_position = location_rack_position
        # Device Type
        netbox_device_type_id = (netbox_device.get("device_type") or {}).get("id")
        if netbox_device_type_id and (
            self.device_type is None
            or self.device_type.netbox_id != netbox_device_type_id
        ):
            self.device_type = DeviceType.get_or_create_from_netbox(
                netbox_device_type_id
            )
        self.save()
        self.import_netbox_bmcs()

    def shares_netbox_device_with_machine(self) -> bool:
        """
        Return whether the NetBox device of the enclosure is also the device of one of its machines.

        This is the case for a single server, which NetBox knows only as one device.
        """
        if self.netbox_id == 0:
            return False
        return self.machine_set.filter(netbox_id=self.netbox_id).exists()

    def import_netbox_bmcs(self) -> None:
        """
        Create or update the BMCs of the enclosure from the management interfaces of its NetBox device.
        """
        if self.is_virtual:
            logger.info(
                "Skipped importing BMCs of enclosure %s because it is virtual.",
                self.name,
            )
            return
        if self.shares_netbox_device_with_machine():
            logger.info(
                "Skipped importing BMCs of enclosure %s because its NetBox device is the device of one of its "
                "machines, which import the management interfaces.",
                self.name,
            )
            return
        import_netbox_bmcs(
            Netbox.get_instance().check_interface_mgmt_by_id(self.netbox_id),
            enclosure=self,
        )
