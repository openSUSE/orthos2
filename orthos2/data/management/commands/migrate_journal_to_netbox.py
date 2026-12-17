"""
One-off migration of the legacy Orthos 2 annotations (now journal entries) to NetBox.
"""

import os
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from requests import RequestException

from orthos2.data.models import JournalEntry, Machine
from orthos2.utils.netbox import Netbox

TOKEN_ENV = "ORTHOS2_NETBOX_WRITE_TOKEN"


class Command(BaseCommand):
    help = (
        "Upload Orthos 2 journal entries that do not exist in NetBox yet. Needs a NetBox token with write "
        "permission, passed via --token or the %s environment variable. Machines without a NetBox ID are "
        "skipped and listed at the end." % TOKEN_ENV
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--token",
            help="NetBox API token with write access (default: $%s)." % TOKEN_ENV,
        )
        parser.add_argument(
            "--machine",
            help="Only migrate the entries of the machine with this FQDN.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be uploaded without changing NetBox or Orthos 2.",
        )

    @staticmethod
    def _comment(entry: JournalEntry) -> str:
        """
        The NetBox server assigns author and timestamp itself when an entry is created, so keep the original
        provenance in the text.
        """
        reporter = entry.reporter.username if entry.reporter else "unknown"
        created = entry.created.strftime("%Y-%m-%d %H:%M")
        return f"[Orthos 2 annotation by {reporter} on {created}] {entry.text}"

    def handle(self, *args: Any, **options: Any) -> None:
        token: Optional[str] = options["token"] or os.environ.get(TOKEN_ENV)
        dry_run: bool = options["dry_run"]
        if not token and not dry_run:
            raise CommandError(
                "A NetBox token with write access is required (--token or $%s)."
                % TOKEN_ENV
            )
        if not settings.NETBOX_URL:
            raise CommandError("ORTHOS2_NETBOX_URL is not configured.")

        # Deliberately not Netbox.get_instance(): that singleton is built from the read-only runtime token
        # (settings.NETBOX_TOKEN), so it can never carry the write token of this command.
        client = Netbox(settings.NETBOX_URL, token or "")

        machines = Machine.objects.filter(
            journal_entries__netbox_id__isnull=True
        ).distinct()
        if options["machine"]:
            machines = machines.filter(fqdn=options["machine"])
            if not machines.exists():
                raise CommandError(
                    "No machine %r with journal entries to migrate."
                    % options["machine"]
                )

        uploaded = 0
        failed = 0
        skipped: List[Machine] = []
        for machine in machines.order_by("fqdn"):
            pending = machine.journal_entries.filter(netbox_id__isnull=True).order_by(
                "created"
            )
            if not machine.netbox_id:
                skipped.append(machine)
                continue
            object_type = Netbox.journal_object_type(machine.system.virtual)
            for entry in pending:
                if dry_run:
                    self.stdout.write(
                        "Would upload entry %d of %s to %s %d."
                        % (entry.pk, machine.fqdn, object_type, machine.netbox_id)
                    )
                    uploaded += 1
                    continue
                try:
                    result: Dict[str, Any] = client.create_journal_entry(
                        object_type,
                        machine.netbox_id,
                        self._comment(entry),
                        entry.kind,
                    )
                except RequestException as err:
                    failed += 1
                    self.stderr.write(
                        "Failed to upload entry %d of %s: %s"
                        % (entry.pk, machine.fqdn, err)
                    )
                    continue
                entry.netbox_id = result["id"]
                entry.save(update_fields=["netbox_id"])
                uploaded += 1

        self.stdout.write(
            "%s %d journal entries; %d failed."
            % ("Would upload" if dry_run else "Uploaded", uploaded, failed)
        )
        if skipped:
            self.stderr.write(
                "\nThe following machines have journal entries but no NetBox ID, so nothing was uploaded:"
            )
            for machine in skipped:
                self.stderr.write("  - %s" % machine.fqdn)
            self.stderr.write(
                "Please add these machines to NetBox, set their NetBox ID in Orthos 2 and run this command again."
            )
        if skipped or failed:
            raise CommandError(
                "%d machine(s) skipped, %d upload(s) failed." % (len(skipped), failed)
            )
