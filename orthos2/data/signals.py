"""
Signal receivers of the data app.

"DataConfig.ready()" imports this module, so the receivers are connected in every process, including the taskmanager,
where NetBox imports change BMCs.
"""

import logging
import os
import time
from typing import Any, Iterable, Optional

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Model
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import Signal, receiver

from orthos2.data.models import (
    BMC,
    Enclosure,
    Machine,
    NetworkInterface,
    RemotePowerDevice,
    SerialConsole,
    ServerConfig,
)
from orthos2.taskmanager import tasks
from orthos2.taskmanager.models import TaskManager
from orthos2.utils.cobbler import CobblerServer
from orthos2.utils.misc import Serializer

logger = logging.getLogger("orthos")


signal_cobbler_regenerate = Signal()
signal_cobbler_sync_dhcp = Signal()
signal_cobbler_machine_update = Signal()
signal_cobbler_remotepowerdevice_update = Signal()
signal_serialconsole_regenerate = Signal()
signal_serialconsole_sol_deactivate = Signal()
signal_motd_regenerate = Signal()
signal_enclosure_bmcs_sync = Signal()


@receiver(post_save, sender=Machine)
def machine_post_save(
    sender: Any, instance: Machine, *args: Any, **kwargs: Any
) -> None:
    """
    Post action after machine is saved.

    When a machine gets added, the primary (initial) network interface gets added. If the MAC
    address changed for primary network interface, a new primary network interface gets added
    whereas the other network interfaces remain.

    Systems with 'administrative' flag set do only get one single network interface.
    """
    if not instance.mac_address:
        return

    try:
        primary_networkinterface = NetworkInterface.objects.get(
            machine=instance, primary=True
        )
    except ObjectDoesNotExist:
        primary_networkinterface = None
    if primary_networkinterface:
        if primary_networkinterface.mac_address.upper() != instance.mac_address.upper():

            networkinterface, _created = instance.networkinterfaces.get_or_create(  # type: ignore
                machine=instance, mac_address=instance.mac_address
            )

            networkinterface.primary = True
            networkinterface.mac_address = instance.mac_address

            primary_networkinterface.primary = False
            primary_networkinterface.save()

            networkinterface.save()

            if instance.system.administrative:
                primary_networkinterface.delete()


@receiver(pre_delete, sender=Machine)
def machine_pre_delete(
    sender: Any, instance: Machine, *args: Any, **kwargs: Any
) -> None:
    """
    Pre delete action for machine. Save deleted machine object as file for archiving.

    Also remove the machine from the cobbler Server.
    """
    try:
        server = CobblerServer(instance.fqdn_domain)
        server.remove(instance)
    except Exception:
        logger.warning(
            "Failed to remove machine '%s' from Cobbler, skipping.",
            instance.fqdn,
            exc_info=True,
        )

    if instance.is_vm_managed():
        try:
            instance.hypervisor.virtualization_api.remove(instance)  # type: ignore
        except Exception:
            logger.warning(
                "Failed to remove VM '%s' from hypervisor, skipping.",
                instance.fqdn,
                exc_info=True,
            )

    if not ServerConfig.get_server_config_manager().bool_by_key(
        "serialization.execute"
    ):
        return

    output_format = ServerConfig.get_server_config_manager().by_key(
        "serialization.output.format"
    )

    if output_format is None:
        logger.warning(
            "No output format configured. Use 'json' for serialization output format..."
        )
        output_format = Serializer.Format.JSON

    output_directory = ServerConfig.get_server_config_manager().by_key(
        "serialization.output.directory"
    )

    if output_directory is None:
        logger.warning(
            "No output directory configured. Use '/tmp' for serialization output..."
        )
        output_directory = "/tmp"

    if not os.access(output_directory, os.W_OK):
        logger.warning(
            "Target directory '%s' does not exist/is not writeable!", output_directory
        )
        output_directory = "/tmp"

    serialized_data, output_format = instance.serialize(output_format=output_format)

    filename = "{}/{}-{}.{}".format(
        output_directory.rstrip("/"), instance.fqdn, str(time.time()), output_format
    )

    with open(filename, "w") as machine_description:
        machine_description.write(serialized_data)

    logger.info("Machine object serialized (target: '%s')", filename)


@receiver(post_save, sender=RemotePowerDevice)
def remote_power_device_post_save(
    sender: Any, instance: RemotePowerDevice, *args: Any, **kwargs: Any
) -> None:
    """
    Add or update the Cobbler system for a given RemotePowerDevice.
    """
    task = tasks.UpdateCobblerRemotePowerDevice(instance.id)
    TaskManager.add(task)


@receiver(pre_delete, sender=RemotePowerDevice)
def remote_power_device_pre_delete(
    sender: Any, instance: RemotePowerDevice, *args: Any, **kwargs: Any
) -> None:
    """
    Remove the Cobbler system for a given RemotePowerDevice before it is deleted.
    """
    try:
        server = CobblerServer(instance.domain)
        server.remove_by_name(instance.fqdn)
    except Exception:
        logger.warning(
            "Failed to remove remote power device '%s' from Cobbler, skipping.",
            instance.fqdn,
            exc_info=True,
        )


@receiver(post_save, sender=SerialConsole)
def serialconsole_post_save(
    sender: Any, instance: SerialConsole, *args: Any, **kwargs: Any
) -> None:
    """
    Regenerate cscreen server configs if a serial console info got changed.
    """
    if not instance.machine.fqdn_domain.cscreen_server:
        return
    signal_serialconsole_regenerate.send(  # type: ignore
        sender=SerialConsole,
        cscreen_server_fqdn=instance.machine.fqdn_domain.cscreen_server.fqdn,
    )


@receiver(post_delete, sender=SerialConsole)
def serialconsole_post_delete(
    sender: Any, instance: SerialConsole, *args: Any, **kwargs: Any
) -> None:
    """
    Regenerate cscreen server configs if a serial console got deleted.
    """
    if not instance.machine.fqdn_domain.cscreen_server:
        return
    signal_serialconsole_regenerate.send(  # type: ignore
        sender=SerialConsole,
        cscreen_server_fqdn=instance.machine.fqdn_domain.cscreen_server.fqdn,
    )


@receiver(signal_serialconsole_regenerate)
def regenerate_serialconsole(
    sender: Any, cscreen_server_fqdn: str, *args: Any, **kwargs: Any
) -> None:
    """
    Create `RegenerateSerialConsole()` task here.

    This should be the one and only place for creating this task.
    """
    if cscreen_server_fqdn is not None:  # type: ignore[reportUnnecessaryComparison]
        task = tasks.RegenerateSerialConsole(cscreen_server_fqdn)
        TaskManager.add(task)


@receiver(signal_serialconsole_sol_deactivate)
def deactivate_serialconsole_sol(
    sender: Any, machine_id: int, *args: Any, **kwargs: Any
) -> None:
    """Create `DeactivateSerialOverLan()` task here."""
    task = tasks.DeactivateSerialOverLan(machine_id)
    TaskManager.add(task)


@receiver(signal_cobbler_regenerate)
def regenerate_cobbler(
    sender: Any, domain_id: Optional[int], *args: Any, **kwargs: Any
) -> None:
    """
    Create `RegenerateCobbler()` task here.

    This should be the one and only place for creating this task.
    """
    if domain_id is None:
        task = tasks.RegenerateCobbler()
    else:
        task = tasks.RegenerateCobbler(domain_id)

    TaskManager.add(task)


@receiver(signal_cobbler_sync_dhcp)
def cobbler_sync_dhcp(sender: Any, domain_id: int, *args: Any, **kwargs: Any) -> None:
    """
    Create `RegenerateCobbler()` task here.

    This should be the one and only place for creating this task.
    """
    task = tasks.SyncCobblerDHCP(domain_id)
    TaskManager.add(task)


@receiver(signal_cobbler_machine_update)
def update_cobbler_machine(
    sender: Any, domain_id: int, machine_id: int, *args: Any, **kwargs: Any
) -> None:
    """
    Create `RegenerateCobbler()` task here.

    This should be the one and only place for creating this task.
    """
    task = tasks.UpdateCobblerMachine(domain_id, machine_id)
    TaskManager.add(task)


@receiver(signal_motd_regenerate)
def regenerate_motd(sender: Any, fqdn: str, *args: Any, **kwargs: Any) -> None:
    """
    Create `RegenerateMOTD()` task here.

    This should be the one and only place for creating this task.
    """
    task = tasks.RegenerateMOTD(fqdn)
    TaskManager.add(task)


@receiver(signal_cobbler_remotepowerdevice_update)
def update_cobbler_remotepowerdevice(
    sender: Any, device_id: int, *args: Any, **kwargs: Any
) -> None:
    """
    Create `RegenerateCobbler()` task here.

    This should be the one and only place for creating this task.
    """
    task = tasks.UpdateCobblerRemotePowerDevice(device_id)
    TaskManager.add(task)


def enqueue_enclosure_bmc_sync(
    enclosure_ids: Iterable[Optional[int]], only_with_bmcs: bool = False
) -> None:
    """
    Create `SyncEnclosureBMCs()` tasks for the given enclosures.

    This should be the one and only place for creating this task.

    :param enclosure_ids: The enclosures to sync. None values are ignored.
    :param only_with_bmcs: Skip enclosures without BMCs. Must be False if a BMC of the enclosure just got removed,
                           because its dedicated Cobbler system has to be removed as well.
    """
    for enclosure_id in sorted({pk for pk in enclosure_ids if pk is not None}):
        if (
            only_with_bmcs
            and not BMC.objects.filter(enclosure_id=enclosure_id).exists()
        ):
            continue
        TaskManager.add(tasks.SyncEnclosureBMCs(enclosure_id))


def _machine_enclosure_id(machine_id: Optional[int]) -> Optional[int]:
    """
    Return the enclosure of a machine, None if the machine doesn't exist (anymore).
    """
    if machine_id is None:
        return None
    return (
        Machine.objects.filter(pk=machine_id)
        .values_list("enclosure_id", flat=True)
        .first()
    )


def update_machine_of_bmc(machine_id: Optional[int]) -> None:
    """
    Update the Cobbler system and the serial console configuration of a machine whose own BMCs changed.

    Cobbler has an interface for every BMC of the machine and switches the power with the primary BMC; the IPMI serial
    console uses the primary BMC as well.

    :param machine_id: The machine to update. Nothing happens for None or a machine that doesn't exist (anymore).
    """
    if machine_id is None:
        return
    row = (
        Machine.objects.filter(pk=machine_id)
        .values_list("fqdn_domain_id", "fqdn_domain__cscreen_server__fqdn")
        .first()
    )
    if row is None:
        return
    domain_id, cscreen_server_fqdn = row
    signal_cobbler_machine_update.send(  # type: ignore
        sender=BMC, domain_id=domain_id, machine_id=machine_id
    )
    signal_cobbler_sync_dhcp.send(sender=BMC, domain_id=domain_id)  # type: ignore
    if cscreen_server_fqdn is not None:
        signal_serialconsole_regenerate.send(  # type: ignore
            sender=BMC, cscreen_server_fqdn=cscreen_server_fqdn
        )


def _deleted_by_other_model(origin: Any) -> bool:
    """
    Return whether a deletion started at the machine or enclosure that owns the BMC.

    Other origins, e.g. the fence agent, delete BMCs of machines that still exist and need an update.
    """
    # The origin is the model instance or the queryset that delete() was called on.
    model = (
        type(origin) if isinstance(origin, Model) else getattr(origin, "model", None)
    )
    return model is not None and issubclass(model, (Machine, Enclosure))


@receiver(
    post_delete,
    sender=BMC,
    dispatch_uid="orthos2.data.signals.promote_next_primary_bmc",
)
def promote_next_primary_bmc(
    sender: Any, instance: BMC, *args: Any, **kwargs: Any
) -> None:
    """
    Promote the oldest remaining BMC of the owner if the primary BMC got deleted.
    """
    if not instance.primary:
        return
    successor = instance.sibling_bmcs().order_by("pk").first()
    if successor is None:
        return
    # update() instead of save(): promoting must not re-run the side effects of BMC.save().
    BMC.objects.filter(pk=successor.pk).update(primary=True)


@receiver(post_save, sender=BMC, dispatch_uid="orthos2.data.signals.bmc_post_save")
def bmc_post_save(
    sender: Any, instance: BMC, created: bool, *args: Any, **kwargs: Any
) -> None:
    """
    Update Cobbler after a BMC was saved with changes that Cobbler uses.

    A changed interface of an enclosure BMC can change its Cobbler representation. A machine BMC only matters for the
    enclosure if it is new or moved, because a machine with own BMC doesn't use the BMCs of its enclosure. The machines
    that own the BMC before and after the save get their Cobbler system and serial console updated.
    """
    if kwargs.get("raw"):
        return
    changed = instance.changed_fields()
    if not changed:
        return
    old_machine_id, old_enclosure_id = instance.original_owner
    moved = (old_machine_id, old_enclosure_id) != (
        instance.machine_id,
        instance.enclosure_id,
    )
    if changed & set(BMC.INTERFACE_FIELDS):
        enqueue_enclosure_bmc_sync([instance.enclosure_id])
    if created or moved:
        enqueue_enclosure_bmc_sync([old_enclosure_id])
        enqueue_enclosure_bmc_sync(
            [
                _machine_enclosure_id(old_machine_id),
                _machine_enclosure_id(instance.machine_id),
            ],
            only_with_bmcs=True,
        )
    for machine_id in sorted(
        {pk for pk in (old_machine_id, instance.machine_id) if pk is not None}
    ):
        update_machine_of_bmc(machine_id)


@receiver(post_delete, sender=BMC, dispatch_uid="orthos2.data.signals.bmc_post_delete")
def bmc_post_delete(sender: Any, instance: BMC, *args: Any, **kwargs: Any) -> None:
    """
    Update Cobbler after a BMC got deleted.

    Syncs the enclosure of a deleted enclosure BMC, or the enclosure of the machine that lost its own BMC, and updates
    the machine. That update also covers the BMC that "promote_next_primary_bmc" promoted, which uses update() and
    therefore sends no signal. A machine that is deleted itself is not updated.
    """
    enqueue_enclosure_bmc_sync([instance.enclosure_id])
    enqueue_enclosure_bmc_sync(
        [_machine_enclosure_id(instance.machine_id)], only_with_bmcs=True
    )
    if not _deleted_by_other_model(kwargs.get("origin")):
        update_machine_of_bmc(instance.machine_id)


@receiver(
    post_delete,
    sender=Machine,
    dispatch_uid="orthos2.data.signals.machine_post_delete",
)
def machine_post_delete(
    sender: Any, instance: Machine, *args: Any, **kwargs: Any
) -> None:
    """
    Sync the enclosure of a deleted machine, as the number of machines that use its BMCs may have changed.
    """
    enqueue_enclosure_bmc_sync([instance.enclosure_id], only_with_bmcs=True)


@receiver(
    signal_enclosure_bmcs_sync,
    dispatch_uid="orthos2.data.signals.sync_enclosure_bmcs",
)
def sync_enclosure_bmcs(
    sender: Any, enclosure_ids: Iterable[Optional[int]], *args: Any, **kwargs: Any
) -> None:
    """
    Sync the enclosures of a machine whose use of enclosure BMCs may have changed.
    """
    enqueue_enclosure_bmc_sync(enclosure_ids, only_with_bmcs=True)
