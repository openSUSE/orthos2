"""
This module contains all tasks that need to be performed together with NetBox.
"""

import datetime
import logging
from typing import Any, Dict, Optional

from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from django.utils.dateparse import parse_datetime

from orthos2.data.models import (
    BMC,
    DeviceType,
    Enclosure,
    JournalEntry,
    Machine,
    Manufacturer,
    NetworkInterface,
    RemotePowerDevice,
)
from orthos2.data.models.netboxorthoscomparision import NetboxOrthosComparisionRun
from orthos2.taskmanager.models import Task
from orthos2.utils.netbox import Netbox, unwrap_custom_field_choice

logger = logging.getLogger("tasks")


class NetboxFetchEnclosure(Task):
    """
    Fetch information from Netbox API for an enclosure.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all enclosures.")
        for enclosure in Enclosure.objects.all():
            logger.debug('Fetching enclosure "%s" - Start', enclosure.name)
            enclosure.fetch_netbox()
            logger.debug('Fetching enclosure "%s" - End', enclosure.name)


class NetboxFetchMachine(Task):
    """
    Iterate over all machines and fetch information from Netbox.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all machines.")
        for machine in Machine.objects.all():
            logger.debug('Fetching machine "%s" - Start', machine.fqdn)
            machine.fetch_netbox()
            logger.debug('Fetching machine "%s" - End', machine.fqdn)


class NetboxFetchBMC(Task):
    """
    Iterate over all BMCs and try to match them to NetBox objects.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all BMCs.")
        for bmc in BMC.objects.all():
            logger.debug('Fetching bmc "%s" - Start', bmc.mac)
            try:
                bmc.fetch_netbox()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception('Fetching bmc "%s" failed', bmc.mac)
                continue
            logger.debug('Fetching bmc "%s" - End', bmc.mac)


class NetboxFetchNetworkInterface(Task):
    """
    Iterate over all network interfaces and try to match them to NetBox objects.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all machines.")
        for network_interface in NetworkInterface.objects.all():
            logger.debug(
                'Fetching network interface "%s" - Start', network_interface.name
            )
            network_interface.fetch_netbox()
            logger.debug(
                'Fetching network interface "%s" - End', network_interface.name
            )


class NetboxFetchManufacturer(Task):
    """
    Iterate over all manufacturers and fetch information from Netbox.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all manufacturers.")
        for manufacturer in Manufacturer.objects.all():
            logger.debug('Fetching manufacturer "%s" - Start', manufacturer.name)
            manufacturer.fetch_netbox()
            logger.debug('Fetching manufacturer "%s" - End', manufacturer.name)


class NetboxFetchDeviceType(Task):
    """
    Iterate over all device types and fetch information from Netbox.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Fetching information from Netbox API for all device types.")
        for devicetype in DeviceType.objects.all():
            logger.debug('Fetching device type "%s" - Start', devicetype.name)
            devicetype.fetch_netbox()
            logger.debug('Fetching device type "%s" - End', devicetype.name)


class NetboxFetchRemotePowerDevice(Task):
    """
    Fetch a single Remote Power Device from NetBox.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            "Fetching information from Netbox API for all remote power devices."
        )
        for remote_power_device in RemotePowerDevice.objects.all():
            logger.debug(
                'Fetching remote power device "%s" - Start', remote_power_device.fqdn
            )
            remote_power_device.fetch_netbox()
            logger.debug(
                'Fetching remote power device "%s" - End', remote_power_device.fqdn
            )


class NetboxFetchFullMachine(Task):
    """
    Fetch a single full machine with its subobjects and its journal.
    """

    def __init__(self, machine_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.machine_pk = machine_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            "Fetching information from Netbox API for machine with pk %s.",
            self.machine_pk,
        )
        try:
            machine = Machine.objects.get(pk=self.machine_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested machine doesn't exist!") from err
        machine.enclosure.fetch_netbox()
        machine.fetch_netbox()
        for bmc in machine.bmcs.all():
            bmc.fetch_netbox()
        for intf in machine.networkinterfaces.all():
            intf.fetch_netbox()
        # The journal is mirrored last so a NetBox error there can't keep the machine data above from being updated.
        NetboxFetchJournal(self.machine_pk).execute()


class NetboxFetchFullEnclosure(Task):
    """
    Fetch a single enclosure.
    """

    def __init__(self, enclosure_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.enclosure_pk = enclosure_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            "Fetching information from Netbox API for enclosure with pk %s.",
            self.enclosure_pk,
        )
        try:
            enclosure = Enclosure.objects.get(pk=self.enclosure_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested machine doesn't exist!") from err
        enclosure.fetch_netbox()
        for bmc in enclosure.bmcs.all():
            try:
                bmc.fetch_netbox()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception('Fetching bmc "%s" failed', bmc.mac)


class NetboxFetchFullManufacturer(Task):
    """
    Fetch a single manufacturer.
    """

    def __init__(self, manufacturer_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.manufacturer_pk = manufacturer_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            "Fetching information from Netbox API for manufacturer with pk %s.",
            self.manufacturer_pk,
        )
        try:
            manufacturer = Manufacturer.objects.get(pk=self.manufacturer_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested manufacturer doesn't exist!") from err
        manufacturer.fetch_netbox()


class NetboxFetchFullDeviceType(Task):
    """
    Fetch a single device type.
    """

    def __init__(self, devicetype_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.devicetype_pk = devicetype_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            "Fetching information from Netbox API for device type with pk %s.",
            self.devicetype_pk,
        )
        try:
            devicetype = DeviceType.objects.get(pk=self.devicetype_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested device type doesn't exist!") from err
        devicetype.fetch_netbox()


class NetboxCompareFullMachine(Task):
    """
    Compare a single full machine with its subobjects.
    """

    def __init__(self, machine_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.machine_pk = machine_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            'Comparing information from Netbox API for machine "%s".', self.machine_pk
        )
        try:
            machine = Machine.objects.get(pk=self.machine_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested machine doesn't exist!") from err
        machine.enclosure.compare_netbox()
        machine.compare_netbox()
        for bmc in machine.bmcs.all():
            bmc.compare_netbox()
        for intf in machine.networkinterfaces.all():
            intf.compare_netbox()


class NetboxCompareEnclosure(Task):
    """
    Compare a single enclosure with its subobjects.
    """

    def __init__(self, enclosure_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.enclosure_pk = enclosure_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            'Comparing information from Netbox API for enclosure "%s".',
            self.enclosure_pk,
        )
        try:
            enclosure = Enclosure.objects.get(pk=self.enclosure_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested enclosure doesn't exist!") from err
        enclosure.compare_netbox()
        for bmc in enclosure.bmcs.all():
            try:
                bmc.compare_netbox()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception('Comparing bmc "%s" failed', bmc.mac)


class NetboxCompareManufacturer(Task):
    """
    Compare a single manufacturer.
    """

    def __init__(self, manufacturer_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.manufacturer_pk = manufacturer_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            'Comparing information from Netbox API for manufacturer "%s".',
            self.manufacturer_pk,
        )
        try:
            manufacturer = Manufacturer.objects.get(pk=self.manufacturer_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested manufacturer doesn't exist!") from err
        manufacturer.compare_netbox()


class NetboxCompareDeviceType(Task):
    """
    Compare a single device type.
    """

    def __init__(self, devicetype_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.devicetype_pk = devicetype_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            'Comparing information from Netbox API for device type "%s".',
            self.devicetype_pk,
        )
        try:
            devicetype = DeviceType.objects.get(pk=self.devicetype_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested device type doesn't exist!") from err
        devicetype.compare_netbox()


class NetboxCompareRemotePowerDevice(Task):
    """
    Compare a single remote power device.
    """

    def __init__(self, remote_power_device_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.remote_power_device_pk = remote_power_device_id

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info(
            'Comparing information from Netbox API for remote power device "%s".',
            self.remote_power_device_pk,
        )
        try:
            remote_power_device = RemotePowerDevice.objects.get(
                pk=self.remote_power_device_pk
            )
        except ObjectDoesNotExist as err:
            raise ValueError("Requested remote power device doesn't exist!") from err
        remote_power_device.compare_netbox()


class NetboxCleanupComparisionResults(Task):
    """
    Cleanup old NetBox comparison results.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        logger.info("Cleaning up old NetBox comparison results.")

        # Delete all results older than 14 days
        NetboxOrthosComparisionRun.objects.filter(
            compare_timestamp__lt=datetime.datetime.now() - datetime.timedelta(days=14)
        ).delete()


class NetboxFetchJournal(Task):
    """
    Mirror the NetBox journal entries of a single machine into Orthos 2.

    NetBox is the source of truth: entries are created and updated locally, and local entries that
    were removed in NetBox are deleted. Local entries without a NetBox ID have not been migrated to
    NetBox yet (see ``migrate_journal_to_netbox``) and are never touched.
    """

    def __init__(self, machine_id: int) -> None:
        """
        Constructor to initialize the task.
        """
        self.machine_pk = machine_id

    @staticmethod
    def _reporter(
        api: Netbox, remote: Dict[str, Any], cache: Dict[int, Optional[User]]
    ) -> Optional[User]:
        """
        Resolve the NetBox author of a journal entry to the Orthos 2 user of the same name.

        The NetBox server only returns the ID of the author, so resolve it to a NetBox username first.
        Authors without an Orthos 2 account are left empty.
        """
        created_by = remote.get("created_by")
        if isinstance(created_by, dict):
            created_by = created_by.get("id")
        if not isinstance(created_by, int):
            return None
        if created_by not in cache:
            username = api.fetch_username(created_by)
            cache[created_by] = (
                User.objects.filter(username=username).first() if username else None
            )
        return cache[created_by]

    def execute(self) -> None:
        """
        Executes the task.
        """
        try:
            machine = Machine.objects.get(pk=self.machine_pk)
        except ObjectDoesNotExist as err:
            raise ValueError("Requested machine doesn't exist!") from err
        if not machine.netbox_id:
            logger.info("Machine %s has no NetBox ID, skipping journal.", machine.fqdn)
            return

        logger.info("Fetching NetBox journal entries for %s.", machine.fqdn)
        # An exception here aborts before any local change, so a NetBox outage never deletes data.
        api = Netbox.get_instance()
        remote_entries = api.fetch_journal_entries(
            Netbox.journal_object_type(machine.system.virtual), machine.netbox_id
        )

        remote_ids = set()
        reporters: Dict[int, Optional[User]] = {}
        for remote in remote_entries:
            remote_ids.add(remote["id"])
            defaults: Dict[str, Any] = {
                "machine": machine,
                # NetBox 4.7+ returns choices as {"value": ..., "label": ...}
                "kind": unwrap_custom_field_choice(remote.get("kind"))
                or JournalEntry.KIND_INFO,
                "text": remote.get("comments") or "",
                "reporter": self._reporter(api, remote, reporters),
            }
            created = parse_datetime(remote.get("created") or "")
            if created is not None:
                defaults["created"] = created
            JournalEntry.objects.update_or_create(
                netbox_id=remote["id"], defaults=defaults
            )

        JournalEntry.objects.filter(machine=machine, netbox_id__isnull=False).exclude(
            netbox_id__in=remote_ids
        ).delete()


class NetboxFetchAllJournals(Task):
    """
    Queue a journal pull for every machine that is linked to NetBox.
    """

    def execute(self) -> None:
        """
        Executes the task.
        """
        from orthos2.taskmanager.models import TaskManager

        for machine in Machine.objects.exclude(netbox_id=0):
            TaskManager.add(NetboxFetchJournal(machine.pk))
