import logging
from typing import List

from orthos2.data.models import Machine
from orthos2.taskmanager import tasks
from orthos2.taskmanager.models import Task, TaskManager, TaskResult
from orthos2.taskmanager.tasks.ansible import Ansible

logger = logging.getLogger("tasks")


class DailyMachineChecks(Task):
    """Trigger full machine check/scan for all qualified machines."""

    is_running = False

    def __init__(self) -> None:
        if DailyMachineChecks.is_running:
            raise Exception("Scan via already running")
        DailyMachineChecks.is_running = True

    @staticmethod
    def do_scan_all() -> None:
        ansible_scan: List[str] = []
        for machine in Machine.objects.all():
            # only status check for administrative machines
            if machine.administrative or machine.system.administrative:
                action = "status"
            else:
                action = "all"
                ansible_scan.append(machine.fqdn)
            task = tasks.MachineCheck(
                machine.fqdn, tasks.MachineCheck.Scan.to_int(action)
            )
            TaskManager.add(task)
        TaskManager.add(Ansible(ansible_scan))
        DailyMachineChecks.is_running = False

    def execute(self) -> None:
        """Execute the task."""
        DailyMachineChecks.do_scan_all()


class DailyCheckReservationExpirations(Task):
    """Check for expiring reservations for reserved machines."""

    def __init__(self) -> None:
        pass

    def execute(self) -> None:
        """Execute the task."""
        from orthos2.taskmanager import tasks

        for machine in Machine.objects.all():
            if machine.administrative or machine.system.administrative:
                continue

            if machine.reserved_by and not machine.is_reserved_infinite():
                task = tasks.CheckReservationExpiration(machine.fqdn)
                TaskManager.add(task)


class DailyCheckForPrimaryNetwork(Task):
    """Check for machines without primary network interfaces and complain via email."""

    def execute(self) -> None:
        """Execute the task."""
        from orthos2.taskmanager import tasks

        for machine in Machine.objects.all():
            task = tasks.CheckForPrimaryNetwork(machine.fqdn)
            TaskManager.add(task)


class DailyNetboxFetch(Task):
    """
    This daily task is responsible for pulling data from the Netbox API.
    """

    def execute(self) -> None:
        """
        Execute the task.
        """
        from orthos2.taskmanager import tasks

        TaskManager.add(tasks.NetboxFetchEnclosure())
        TaskManager.add(tasks.NetboxFetchManufacturer())
        TaskManager.add(tasks.NetboxFetchDeviceType())
        TaskManager.add(tasks.NetboxFetchMachine())
        TaskManager.add(tasks.NetboxFetchNetworkInterface())
        TaskManager.add(tasks.NetboxFetchBMC())
        TaskManager.add(tasks.NetboxFetchRemotePowerDevice())
        TaskManager.add(tasks.NetboxFetchAllJournals())


class DailyManufacturerDeviceTypeCleanup(Task):
    """
    Delete Manufacturer/DeviceType rows no longer referenced by any Machine
    or Enclosure.
    """

    def execute(self) -> None:
        """
        Execute the task.
        """
        from orthos2.data.models import DeviceType, Manufacturer

        # DeviceType first: DeviceType.manufacturer is on_delete=CASCADE, so a
        # Manufacturer only becomes orphaned once all its DeviceTypes are gone.
        DeviceType.objects.filter(machine__isnull=True, enclosure__isnull=True).delete()
        Manufacturer.objects.filter(devicetype__isnull=True).delete()


class DailyTaskResultCleanup(Task):
    """Delete saved task results older than the configured retention."""

    def execute(self) -> None:
        deleted = TaskResult.prune()
        logger.info("Deleted %d expired task result(s).", deleted)
