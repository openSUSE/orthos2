import logging
from typing import Dict, List

from django.db import transaction
from django.utils import timezone

from orthos2.data.exceptions import ReleaseException
from orthos2.data.models import Machine
from orthos2.taskmanager.models import Task

logger = logging.getLogger("tasks")


def release_machine_if_expired(machine_pk: int) -> bool:
    """
    Release a machine if (and only if) its reservation has ended.

    The machine row is locked and re-read inside a transaction, so concurrent releases (daily check
    and the five minute task) and extensions made after the caller loaded the machine are respected.

    :param machine_pk: Primary key of the machine.
    :returns: True if the machine was released by this call, False if there was nothing to do.
    :raises ReleaseException: If the machine turned out not to be reserved while releasing.
    """
    with transaction.atomic():
        try:
            machine = (
                Machine.objects.select_for_update()
                .select_related("system")
                .get(pk=machine_pk)
            )
        except Machine.DoesNotExist:
            return False

        user = machine.reserved_by
        reserved_until = machine.reserved_until
        if user is None or machine.reserved_permanently or reserved_until is None:
            return False
        if reserved_until > timezone.now():
            return False
        if machine.administrative or machine.system.administrative:
            return False

        machine.release(user)
        return True


class ReleaseExpiredReservations(Task):
    """
    Release all machines whose reservation has ended.

    This is a safety net that is enqueued frequently by the task executer, because the daily
    expiration check alone releases hourly reservations too late.
    """

    def execute(self) -> Dict[str, List[str]]:
        """Execute the task."""
        released: List[str] = []
        machines = Machine.objects.filter(
            reserved_by__isnull=False,
            reserved_permanently=False,
            reserved_until__isnull=False,
            reserved_until__lte=timezone.now(),
        ).select_related("system")
        for machine in machines:
            try:
                if release_machine_if_expired(machine.pk):
                    released.append(machine.fqdn)
            except ReleaseException:
                logger.info(
                    "Machine %s was already released, nothing to do", machine.fqdn
                )
            except Exception:
                logger.exception(
                    "Releasing expired reservation of %s failed", machine.fqdn
                )
        return {"released": released}
