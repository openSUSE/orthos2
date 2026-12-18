"""
Tests for the receivers that keep Cobbler up to date when BMCs change.
"""

import json
import os
import subprocess  # nosec B404
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple
from unittest.mock import patch

from django.db import connection
from django.db.models.signals import post_save
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

import orthos2
from orthos2.data.models import BMC, Domain, Enclosure, Machine, RemotePowerType, System
from orthos2.taskmanager.models import SingleTask


class BMCReceiverRegistrationTests(TestCase):
    def test_receivers_are_connected_at_startup(self) -> None:
        """
        The BMC receivers must work in processes that import nothing but the models, e.g. the taskmanager.

        Test modules import "orthos2.data.signals" themselves, so this can only be checked in a fresh interpreter.
        """
        # Arrange
        code = textwrap.dedent(
            """
            import json
            import sys

            import django

            django.setup()

            from django.db.models.signals import post_delete, post_save

            from orthos2.data.models import BMC, Machine

            def uids(signal, sender):
                return sorted(
                    key[0]
                    for key, *_ in signal.receivers
                    if key[1] == id(sender) and isinstance(key[0], str)
                )

            print(
                json.dumps(
                    {
                        "signals_imported": "orthos2.data.signals" in sys.modules,
                        "bmc_post_save": uids(post_save, BMC),
                        "bmc_post_delete": uids(post_delete, BMC),
                        "machine_post_delete": uids(post_delete, Machine),
                    }
                )
            )
            """
        )
        env = dict(os.environ)
        env.setdefault("DJANGO_SETTINGS_MODULE", "orthos2.settings")

        # Act
        result = subprocess.run(  # nosec B603
            [sys.executable, "-c", code],
            capture_output=True,
            check=True,
            cwd=Path(orthos2.__file__).resolve().parent.parent,
            env=env,
            text=True,
        )

        # Assert
        state = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertTrue(state["signals_imported"])
        self.assertIn("orthos2.data.signals.bmc_post_save", state["bmc_post_save"])
        self.assertEqual(
            [
                "orthos2.data.signals.bmc_post_delete",
                "orthos2.data.signals.promote_next_primary_bmc",
            ],
            state["bmc_post_delete"],
        )
        self.assertIn(
            "orthos2.data.signals.machine_post_delete",
            state["machine_post_delete"],
        )


class BMCSignalTestCase(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        self.enclosure = Enclosure.objects.get(name="test")
        # "testsys.orthos2.test" has exactly one (primary) BMC in the fixture.
        self.machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.first_bmc = BMC.objects.get(machine=self.machine)
        self.cscreen_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        Domain.objects.filter(pk=self.machine.fqdn_domain_id).update(
            cscreen_server=self.cscreen_server
        )
        SingleTask.objects.all().delete()

    def _machine_bmc(self, suffix: str, **kwargs: object) -> BMC:
        return BMC.objects.create(
            machine=self.machine,
            fqdn=f"bmc-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:DD:00:{suffix}",
            fence_agent=self.fence_agent,
            **kwargs,  # type: ignore[arg-type]
        )

    def _enclosure_bmc(self, suffix: str) -> BMC:
        return BMC.objects.create(
            enclosure=self.enclosure,
            fqdn=f"fsp-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:EE:00:{suffix}",
            fence_agent=self.fence_agent,
        )

    def _tasks(self, name: str) -> List[List[object]]:
        return [
            json.loads(task.arguments)[0]
            for task in SingleTask.objects.filter(name=name)
        ]

    def _machine_updates(self) -> Set[Tuple[int, int]]:
        return {
            (domain_id, machine_id)  # type: ignore[misc]
            for domain_id, machine_id in self._tasks("UpdateCobblerMachine")
        }

    def _assert_machine_updated(self) -> None:
        self.assertEqual(
            self._machine_updates(),
            {(self.machine.fqdn_domain_id, self.machine.pk)},
        )
        self.assertEqual(
            self._tasks("SyncCobblerDHCP"), [[self.machine.fqdn_domain_id]]
        )
        self.assertEqual(
            self._tasks("RegenerateSerialConsole"), [[self.cscreen_server.fqdn]]
        )


class MachineBMCSignalTests(BMCSignalTestCase):
    """
    Changes of the own BMCs of a machine update its Cobbler system and its serial console configuration.
    """

    def test_adding_bmc_updates_machine(self) -> None:
        self._machine_bmc("01")

        self._assert_machine_updated()

    def test_editing_bmc_updates_machine(self) -> None:
        bmc = BMC.objects.get(pk=self.first_bmc.pk)
        bmc.fqdn = "changed-bmc.orthos2.test"
        bmc.save()

        self._assert_machine_updated()

    def test_changing_credentials_updates_machine(self) -> None:
        bmc = BMC.objects.get(pk=self.first_bmc.pk)
        bmc.password = "changed"
        bmc.save()

        self._assert_machine_updated()

    def test_make_primary_updates_machine(self) -> None:
        second = self._machine_bmc("02")
        SingleTask.objects.all().delete()

        second.make_primary()

        self._assert_machine_updated()

    def test_deleting_bmc_updates_machine(self) -> None:
        second = self._machine_bmc("03")
        SingleTask.objects.all().delete()

        second.delete()

        self._assert_machine_updated()

    def test_deleting_primary_bmc_updates_machine_with_promoted_bmc(self) -> None:
        second = self._machine_bmc("04")
        SingleTask.objects.all().delete()

        self.first_bmc.delete()

        second.refresh_from_db()
        self.assertTrue(second.primary)
        self._assert_machine_updated()

    def test_unrelated_save_enqueues_nothing(self) -> None:
        bmc = BMC.objects.get(pk=self.first_bmc.pk)
        bmc.netbox_last_fetch_attempt = timezone.now()
        bmc.status_ipv4 = BMC.StatusIP.REACHABLE
        bmc.save()

        self.assertFalse(SingleTask.objects.exists())

    def test_moving_bmc_updates_both_machines(self) -> None:
        other = self.cscreen_server
        other.bmcs.all().delete()
        SingleTask.objects.all().delete()

        bmc = BMC.objects.get(pk=self.first_bmc.pk)
        bmc.machine = other
        bmc.save()

        self.assertEqual(
            self._machine_updates(),
            {
                (self.machine.fqdn_domain_id, self.machine.pk),
                (other.fqdn_domain_id, other.pk),
            },
        )

    def test_deleting_machine_does_not_update_it(self) -> None:
        self._machine_bmc("05")
        SingleTask.objects.all().delete()

        self.machine.delete()

        self.assertEqual(self._machine_updates(), set())

    def test_fence_agent_delete_updates_machine(self) -> None:
        agent = RemotePowerType.objects.create(name="tmpagent", device="bmc")
        self._machine_bmc("08")
        BMC.objects.filter(fqdn="bmc-08.orthos2.test").update(fence_agent=agent)
        SingleTask.objects.all().delete()

        agent.delete()

        self.assertFalse(BMC.objects.filter(fqdn="bmc-08.orthos2.test").exists())
        self.assertEqual(
            self._machine_updates(), {(self.machine.fqdn_domain_id, self.machine.pk)}
        )

    def test_without_cscreen_server_no_serial_console_regeneration(self) -> None:
        Domain.objects.filter(pk=self.machine.fqdn_domain_id).update(
            cscreen_server=None
        )

        self._machine_bmc("06")

        self.assertEqual(
            self._machine_updates(), {(self.machine.fqdn_domain_id, self.machine.pk)}
        )
        self.assertEqual(self._tasks("RegenerateSerialConsole"), [])

    def test_raw_save_enqueues_nothing(self) -> None:
        post_save.send(
            sender=BMC, instance=self.first_bmc, created=True, raw=True, using="default"
        )

        self.assertFalse(SingleTask.objects.exists())


class EnclosureBMCSignalTests(BMCSignalTestCase):
    """
    Changes of enclosure BMCs only sync the enclosure, and only if Cobbler uses the changed fields.
    """

    def setUp(self) -> None:
        super().setUp()
        self.bmc = self._enclosure_bmc("01")
        SingleTask.objects.all().delete()

    def test_relevant_change_enqueues_sync_only(self) -> None:
        bmc = BMC.objects.get(pk=self.bmc.pk)
        bmc.fqdn = "fsp-changed.orthos2.test"
        bmc.save()

        self.assertEqual(self._tasks("SyncEnclosureBMCs"), [[self.enclosure.pk]])
        self.assertEqual(self._machine_updates(), set())
        self.assertEqual(self._tasks("RegenerateSerialConsole"), [])

    def test_make_primary_enqueues_sync(self) -> None:
        second = self._enclosure_bmc("02")
        SingleTask.objects.all().delete()

        second.make_primary()

        self.assertEqual(self._tasks("SyncEnclosureBMCs"), [[self.enclosure.pk]])
        self.assertEqual(self._machine_updates(), set())

    def test_netbox_fetch_timestamp_enqueues_nothing(self) -> None:
        bmc = BMC.objects.get(pk=self.bmc.pk)
        bmc.netbox_last_fetch_attempt = timezone.now()
        bmc.save()

        self.assertFalse(SingleTask.objects.exists())

    def test_credentials_change_enqueues_nothing(self) -> None:
        bmc = BMC.objects.get(pk=self.bmc.pk)
        bmc.username = "admin"
        bmc.password = "secret"
        bmc.save()

        self.assertFalse(SingleTask.objects.exists())


class FetchNetboxSignalTests(BMCSignalTestCase):
    """
    Fetching from NetBox only enqueues Cobbler tasks if the addresses really changed.
    """

    NETBOX_ID = 42

    def setUp(self) -> None:
        super().setUp()
        Machine.objects.filter(pk=self.machine.pk).update(netbox_id=self.NETBOX_ID)
        Enclosure.objects.filter(pk=self.enclosure.pk).update(netbox_id=self.NETBOX_ID)
        self.machine_bmc = self._machine_bmc("07")
        self.enclosure_bmc = self._enclosure_bmc("07")

    def _fetch(self, bmc: BMC, displays: List[str]) -> BMC:
        ips: List[Dict[str, Any]] = [{"display": display} for display in displays]
        fresh = BMC.objects.get(pk=bmc.pk)
        SingleTask.objects.all().delete()
        with (
            patch.object(fresh, "fetch_netbox_record", return_value={"id": 1}),
            patch.object(fresh, "fetch_netbox_ips", return_value=ips),
        ):
            fresh.fetch_netbox()
        return fresh

    def _store(self, bmc: BMC, v4: str, v6: str) -> None:
        BMC.objects.filter(pk=bmc.pk).update(ip_address_v4=v4, ip_address_v6=v6)

    def _hosts(self) -> List[Tuple[BMC, int]]:
        # The addresses are unique, so every BMC gets its own host part.
        return [(self.enclosure_bmc, 10), (self.machine_bmc, 20)]

    def test_fetch_netbox_unchanged_v4_enqueues_nothing(self) -> None:
        for bmc, host in self._hosts():
            self._store(bmc, f"192.0.2.{host}", None)  # type: ignore[arg-type]

            self._fetch(bmc, [f"192.0.2.{host}/32"])

            self.assertFalse(SingleTask.objects.exists(), bmc.fqdn)

    def test_fetch_netbox_unchanged_dual_stack_enqueues_nothing(self) -> None:
        for bmc, host in self._hosts():
            self._store(bmc, f"192.0.2.{host}", f"2001:db8::{host}")

            fresh = self._fetch(bmc, [f"192.0.2.{host}/22", f"2001:db8::{host}/128"])

            self.assertFalse(SingleTask.objects.exists(), bmc.fqdn)
            self.assertEqual(fresh.ip_address_v4, f"192.0.2.{host}")
            self.assertEqual(fresh.ip_address_v6, f"2001:db8::{host}")

    def test_fetch_netbox_changed_ip_enqueues(self) -> None:
        self._store(self.enclosure_bmc, "192.0.2.10", None)  # type: ignore[arg-type]
        self._fetch(self.enclosure_bmc, ["192.0.2.11/32"])
        self.assertEqual(self._tasks("SyncEnclosureBMCs"), [[self.enclosure.pk]])

        self._store(self.machine_bmc, "192.0.2.20", None)  # type: ignore[arg-type]
        self._fetch(self.machine_bmc, ["192.0.2.21/32"])
        self._assert_machine_updated()


class BMCSnapshotQueryTests(BMCSignalTestCase):
    def test_loading_machines_does_not_query_bmcs(self) -> None:
        with CaptureQueriesContext(connection) as queries:
            machines = list(Machine.objects.all())

        self.assertEqual(len(machines), Machine.objects.count())
        self.assertFalse(
            [query for query in queries if "data_bmc" in query["sql"]],
        )

    def test_loading_bmcs_needs_no_extra_query(self) -> None:
        self._enclosure_bmc("01")
        expected = BMC.objects.count()

        with self.assertNumQueries(1):
            bmcs = list(BMC.objects.all())

        self.assertEqual(len(bmcs), expected)
