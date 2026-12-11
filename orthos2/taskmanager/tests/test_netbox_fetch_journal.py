"""Tests for the NetBox journal pull tasks."""

from typing import Dict, Optional
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase
from requests import HTTPError

from orthos2.data.models import Architecture, Enclosure, JournalEntry, Machine, System
from orthos2.taskmanager.models import SingleTask
from orthos2.taskmanager.tasks.daily import DailyNetboxFetch
from orthos2.taskmanager.tasks.netbox import (
    NetboxFetchAllJournals,
    NetboxFetchFullMachine,
    NetboxFetchJournal,
)

GET_INSTANCE = "orthos2.taskmanager.tasks.netbox.Netbox.get_instance"


class NetboxFetchJournalTest(TestCase):
    fixtures = ["orthos2/data/fixtures/tests/test_domain_orthos2test.json"]

    def setUp(self) -> None:
        self.machine = Machine.objects.create(
            fqdn="linked.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
            netbox_id=42,
        )

    def _pull(
        self, remote: list, usernames: Optional[Dict[int, str]] = None
    ) -> MagicMock:
        api = MagicMock()
        api.fetch_journal_entries.return_value = remote
        api.fetch_username.side_effect = (usernames or {}).get
        with patch(GET_INSTANCE, return_value=api):
            NetboxFetchJournal(self.machine.pk).execute()
        return api

    def test_creates_entries(self) -> None:
        User.objects.create(username="alice")
        api = self._pull(
            [
                {
                    "id": 10,
                    # Shapes as returned by NetBox 4.7
                    "kind": {"value": "warning", "label": "Warning"},
                    "comments": "disk failing",
                    "created": "2026-01-02T03:04:05Z",
                    "created_by": 5,
                }
            ],
            usernames={5: "alice"},
        )

        entry = JournalEntry.objects.get(netbox_id=10)
        self.assertEqual(entry.machine, self.machine)
        self.assertEqual(entry.kind, "warning")
        self.assertEqual(entry.text, "disk failing")
        self.assertEqual(entry.reporter.username, "alice")  # type: ignore
        self.assertEqual(entry.created.year, 2026)
        api.fetch_journal_entries.assert_called_once_with("dcim.device", 42)

    def test_unknown_netbox_author_leaves_reporter_empty(self) -> None:
        self._pull(
            [{"id": 10, "kind": {"value": "info"}, "comments": "x", "created_by": 9}],
            usernames={9: "nobody-in-orthos"},
        )

        self.assertIsNone(JournalEntry.objects.get(netbox_id=10).reporter)

    def test_updates_existing_entry(self) -> None:
        JournalEntry.objects.create(machine=self.machine, netbox_id=10, text="old")

        self._pull([{"id": 10, "kind": "info", "comments": "new"}])

        self.assertEqual(JournalEntry.objects.get(netbox_id=10).text, "new")
        self.assertEqual(JournalEntry.objects.count(), 1)

    def test_deletes_entries_removed_in_netbox(self) -> None:
        JournalEntry.objects.create(machine=self.machine, netbox_id=10, text="gone")
        JournalEntry.objects.create(machine=self.machine, netbox_id=11, text="kept")

        self._pull([{"id": 11, "kind": "info", "comments": "kept"}])

        self.assertEqual(
            list(JournalEntry.objects.values_list("netbox_id", flat=True)), [11]
        )

    def test_keeps_unmigrated_local_entries(self) -> None:
        JournalEntry.objects.create(machine=self.machine, text="legacy")

        self._pull([])

        self.assertTrue(JournalEntry.objects.filter(text="legacy").exists())

    def test_does_not_touch_other_machines(self) -> None:
        other = Machine.objects.create(
            fqdn="other.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
            netbox_id=43,
        )
        JournalEntry.objects.create(machine=other, netbox_id=99, text="other")

        self._pull([])

        self.assertTrue(JournalEntry.objects.filter(netbox_id=99).exists())

    def test_netbox_failure_keeps_data(self) -> None:
        JournalEntry.objects.create(machine=self.machine, netbox_id=10, text="x")
        api = MagicMock()
        api.fetch_journal_entries.side_effect = HTTPError("503")

        with patch(GET_INSTANCE, return_value=api):
            with self.assertRaises(HTTPError):
                NetboxFetchJournal(self.machine.pk).execute()

        self.assertTrue(JournalEntry.objects.filter(netbox_id=10).exists())

    def test_virtual_machine_uses_vm_type(self) -> None:
        Machine.objects.filter(pk=self.machine.pk).update(
            system=System.objects.get(name="VM KVM")
        )
        api = self._pull([])
        api.fetch_journal_entries.assert_called_once_with(
            "virtualization.virtualmachine", 42
        )

    def test_machine_without_netbox_id_is_skipped(self) -> None:
        Machine.objects.filter(pk=self.machine.pk).update(netbox_id=0)
        api = self._pull([])
        api.fetch_journal_entries.assert_not_called()

    def test_fan_out_only_queues_linked_machines(self) -> None:
        Machine.objects.create(
            fqdn="unlinked.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
        )

        NetboxFetchAllJournals().execute()

        tasks = SingleTask.objects.filter(name="NetboxFetchJournal")
        self.assertEqual(tasks.count(), 1)
        self.assertIn(str(self.machine.pk), tasks.get().arguments)

    def test_daily_netbox_fetch_queues_journal_pull(self) -> None:
        DailyNetboxFetch().execute()

        self.assertTrue(
            SingleTask.objects.filter(name="NetboxFetchAllJournals").exists()
        )

    def test_full_machine_fetch_refreshes_the_journal(self) -> None:
        """
        "Fetch NetBox" in the machine UI queues the full machine fetch, which has to mirror the journal as well.
        """
        api = MagicMock()
        api.fetch_journal_entries.return_value = [
            {"id": 77, "kind": "info", "comments": "replaced PSU"}
        ]
        api.fetch_username.return_value = None
        JournalEntry.objects.create(machine=self.machine, netbox_id=78, text="removed")

        with (
            patch(GET_INSTANCE, return_value=api),
            patch.object(Enclosure, "fetch_netbox"),
            patch.object(Machine, "fetch_netbox"),
        ):
            NetboxFetchFullMachine(self.machine.pk).execute()

        self.assertEqual(
            list(
                JournalEntry.objects.filter(machine=self.machine).values_list(
                    "netbox_id", "text"
                )
            ),
            [(77, "replaced PSU")],
        )
