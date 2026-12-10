import datetime
from typing import TYPE_CHECKING, Tuple

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

if TYPE_CHECKING:
    from orthos2.types import (
        MandatoryDateTimeField,
        MandatoryMachineForeignKey,
        OptionalUserForeignKey,
    )


class JournalEntry(models.Model):
    """
    Read-only mirror of a NetBox journal entry that belongs to a machine.

    NetBox is the source of truth. Entries are created and removed by the daily NetBox pull or by the
    ``migrate_journal_to_netbox`` management command, never through the Orthos 2 UI or API.
    """

    class Meta:  # type: ignore
        ordering = ["-created"]
        verbose_name_plural = "journal entries"

    KIND_INFO = "info"
    KIND_SUCCESS = "success"
    KIND_WARNING = "warning"
    KIND_DANGER = "danger"
    KIND_CHOICES = [
        (KIND_INFO, "Info"),
        (KIND_SUCCESS, "Success"),
        (KIND_WARNING, "Warning"),
        (KIND_DANGER, "Danger"),
    ]

    # Annotate to allow type checking of autofield
    id: int

    machine: "MandatoryMachineForeignKey" = models.ForeignKey(
        "data.Machine",
        related_name="journal_entries",
        editable=False,
        blank=False,
        on_delete=models.CASCADE,
    )

    netbox_id: "models.PositiveIntegerField[int | None, int | None]" = (
        models.PositiveIntegerField(
            "NetBox ID",
            unique=True,
            null=True,
            blank=True,
            editable=False,
            help_text="ID of the journal entry in NetBox. Empty if not yet uploaded to NetBox.",
        )
    )

    kind: "models.CharField[str, str]" = models.CharField(
        max_length=16, choices=KIND_CHOICES, default=KIND_INFO
    )

    text: "models.TextField[str, str]" = models.TextField(blank=False)

    reporter: "OptionalUserForeignKey" = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=False, editable=False
    )

    created: "MandatoryDateTimeField" = models.DateTimeField(
        "Created at",
        default=timezone.now,
    )

    def natural_key(self) -> Tuple[str, datetime.date]:
        return self.machine.fqdn, self.created

    def __str__(self) -> str:
        return self.machine.fqdn
