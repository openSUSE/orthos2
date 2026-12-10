"""Tests for the migrate_journal_to_netbox management command."""

import os
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from requests import RequestException

from orthos2.data.models import Architecture, JournalEntry, Machine, System

COMMAND = "orthos2.data.management.commands.migrate_journal_to_netbox"


@override_settings(NETBOX_URL="http://netbox.example")
class MigrateJournalToNetboxTest(TestCase):
    fixtures = ["orthos2/data/fixtures/tests/test_domain_orthos2test.json"]

    def _machine(self, name: str, netbox_id: int, system: str = "BareMetal") -> Machine:
        return Machine.objects.create(
            fqdn=f"{name}.orthos2.test",
            system=System.objects.get(name=system),
            architecture=Architecture.objects.get(name="x86_64"),
            netbox_id=netbox_id,
        )

    def _run(self, *args: str, token: str = "secret") -> StringIO:
        err = StringIO()
        call_command(
            "migrate_journal_to_netbox",
            *args,
            token=token,
            stdout=StringIO(),
            stderr=err,
        )
        return err

    def test_uploads_entries_and_stores_netbox_id(self) -> None:
        machine = self._machine("linked", netbox_id=42)
        entry = JournalEntry.objects.create(machine=machine, text="BIOS updated")
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            client = netbox_cls.return_value
            netbox_cls.journal_object_type.return_value = "dcim.device"
            client.create_journal_entry.return_value = {"id": 7}

            self._run()

        entry.refresh_from_db()
        self.assertEqual(entry.netbox_id, 7)
        args = client.create_journal_entry.call_args.args
        self.assertEqual(args[:2], ("dcim.device", 42))
        self.assertIn("BIOS updated", args[2])
        self.assertIn("Orthos 2 annotation", args[2])

    def test_uses_explicit_write_token_not_singleton(self) -> None:
        machine = self._machine("linked", netbox_id=42)
        JournalEntry.objects.create(machine=machine, text="x")
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            netbox_cls.return_value.create_journal_entry.return_value = {"id": 1}

            self._run(token="write-token")

        netbox_cls.assert_called_once_with("http://netbox.example", "write-token")
        netbox_cls.get_instance.assert_not_called()

    def test_virtual_machine_uses_vm_object_type(self) -> None:
        machine = self._machine("vm", netbox_id=5, system="VM KVM")
        JournalEntry.objects.create(machine=machine, text="x")
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            netbox_cls.return_value.create_journal_entry.return_value = {"id": 1}
            self._run()
        netbox_cls.journal_object_type.assert_called_once_with(True)

    def test_machine_without_netbox_id_is_skipped_and_reported(self) -> None:
        machine = self._machine("unlinked", netbox_id=0)
        entry = JournalEntry.objects.create(machine=machine, text="x")
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            err = StringIO()
            with self.assertRaises(CommandError):
                call_command(
                    "migrate_journal_to_netbox",
                    token="t",
                    stdout=StringIO(),
                    stderr=err,
                )

        netbox_cls.return_value.create_journal_entry.assert_not_called()
        entry.refresh_from_db()
        self.assertIsNone(entry.netbox_id)
        self.assertIn("unlinked.orthos2.test", err.getvalue())
        self.assertIn("add these machines to netbox", err.getvalue().lower())

    def test_is_idempotent(self) -> None:
        machine = self._machine("linked", netbox_id=42)
        JournalEntry.objects.create(machine=machine, text="done", netbox_id=3)
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            call_command(
                "migrate_journal_to_netbox",
                token="t",
                stdout=StringIO(),
                stderr=StringIO(),
            )
        netbox_cls.return_value.create_journal_entry.assert_not_called()

    def test_dry_run_changes_nothing(self) -> None:
        machine = self._machine("linked", netbox_id=42)
        entry = JournalEntry.objects.create(machine=machine, text="x")
        with patch(f"{COMMAND}.Netbox") as netbox_cls:
            call_command(
                "migrate_journal_to_netbox",
                dry_run=True,
                stdout=StringIO(),
                stderr=StringIO(),
            )
        netbox_cls.return_value.create_journal_entry.assert_not_called()
        entry.refresh_from_db()
        self.assertIsNone(entry.netbox_id)

    def test_failed_upload_keeps_entry_pending_and_fails(self) -> None:
        machine = self._machine("linked", netbox_id=42)
        entry = JournalEntry.objects.create(machine=machine, text="x")
        client = MagicMock()
        client.create_journal_entry.side_effect = RequestException("boom")
        with patch(f"{COMMAND}.Netbox", return_value=client):
            with self.assertRaises(CommandError):
                call_command(
                    "migrate_journal_to_netbox",
                    token="t",
                    stdout=StringIO(),
                    stderr=StringIO(),
                )
        entry.refresh_from_db()
        self.assertIsNone(entry.netbox_id)

    def test_requires_token(self) -> None:
        with patch.dict("os.environ"):
            os.environ.pop("ORTHOS2_NETBOX_WRITE_TOKEN", None)
            with self.assertRaises(CommandError):
                call_command("migrate_journal_to_netbox", stdout=StringIO())
