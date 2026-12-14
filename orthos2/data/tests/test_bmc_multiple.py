"""
Tests for machines that have more than one BMC.
"""

from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase

from orthos2.data.models import BMC, Machine, RemotePowerType, System


class MultipleBMCTests(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        # Machine "testsys.orthos2.test" has exactly one (primary) BMC in the fixture.
        self.machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.first_bmc = BMC.objects.get(machine=self.machine)
        self.machine_without_bmc = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine_without_bmc.bmcs.all().delete()

    def _new_bmc(self, machine: Machine, suffix: str, **kwargs: object) -> BMC:
        bmc = BMC(
            machine=machine,
            fqdn=f"bmc-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:DD:00:{suffix}",
            fence_agent=self.fence_agent,
            **kwargs,  # type: ignore[arg-type]
        )
        bmc.save()
        return bmc

    def test_fixture_bmc_is_primary(self) -> None:
        self.assertTrue(self.first_bmc.primary)

    def test_first_bmc_becomes_primary_automatically(self) -> None:
        bmc = self._new_bmc(self.machine_without_bmc, "01")

        self.assertTrue(bmc.primary)
        self.assertEqual(self.machine_without_bmc.bmc, bmc)

    def test_second_bmc_can_be_added_and_is_not_primary(self) -> None:
        second = self._new_bmc(self.machine, "02")

        self.assertFalse(second.primary)
        self.assertEqual(self.machine.bmcs.count(), 2)
        self.first_bmc.refresh_from_db()
        self.assertTrue(self.first_bmc.primary)
        self.assertEqual(self.machine.bmc, self.first_bmc)

    def test_bmc_property_is_none_without_bmc(self) -> None:
        self.assertIsNone(self.machine_without_bmc.bmc)
        self.assertFalse(self.machine_without_bmc.has_bmc())

    def test_has_bmc(self) -> None:
        self.assertTrue(self.machine.has_bmc())

    def test_only_one_primary_bmc_per_machine(self) -> None:
        second = self._new_bmc(self.machine, "03")

        with self.assertRaises(IntegrityError), transaction.atomic():
            BMC.objects.filter(pk=second.pk).update(primary=True)

    def test_saving_new_primary_demotes_old_primary(self) -> None:
        second = self._new_bmc(self.machine, "04", primary=True)

        self.first_bmc.refresh_from_db()
        self.assertTrue(second.primary)
        self.assertFalse(self.first_bmc.primary)
        self.assertEqual(self.machine.bmc, second)

    def test_make_primary(self) -> None:
        second = self._new_bmc(self.machine, "05")

        second.make_primary()

        self.first_bmc.refresh_from_db()
        second.refresh_from_db()
        self.assertTrue(second.primary)
        self.assertFalse(self.first_bmc.primary)

    def test_primary_cannot_be_demoted_without_replacement(self) -> None:
        self.first_bmc.primary = False
        self.first_bmc.save()

        self.first_bmc.refresh_from_db()
        self.assertTrue(self.first_bmc.primary)

    def test_deleting_primary_promotes_oldest_remaining(self) -> None:
        second = self._new_bmc(self.machine, "06")
        third = self._new_bmc(self.machine, "07")

        self.first_bmc.delete()

        second.refresh_from_db()
        third.refresh_from_db()
        self.assertTrue(second.primary)
        self.assertFalse(third.primary)
        self.assertEqual(self.machine.bmc, second)

    def test_deleting_secondary_keeps_primary(self) -> None:
        second = self._new_bmc(self.machine, "08")

        second.delete()

        self.first_bmc.refresh_from_db()
        self.assertTrue(self.first_bmc.primary)

    def test_deleting_machine_deletes_all_bmcs(self) -> None:
        self._new_bmc(self.machine, "09")

        self.machine.delete()

        self.assertFalse(BMC.objects.filter(fqdn__startswith="bmc-").exists())
        self.assertFalse(BMC.objects.filter(pk=self.first_bmc.pk).exists())

    def test_machine_save_detects_added_bmc(self) -> None:
        machine = Machine.objects.get(pk=self.machine_without_bmc.pk)
        self._new_bmc(machine, "10")

        with mock.patch(
            "orthos2.data.signals.signal_cobbler_machine_update.send"
        ) as mock_update:
            machine.save()

        mock_update.assert_called_once()

    def test_machine_save_detects_changed_primary_bmc(self) -> None:
        machine = Machine.objects.get(pk=self.machine.pk)
        self.first_bmc.fqdn = "changed-bmc.orthos2.test"
        self.first_bmc.save()

        with mock.patch(
            "orthos2.data.signals.signal_cobbler_machine_update.send"
        ) as mock_update:
            machine.save()

        mock_update.assert_called_once()

    def test_bmc_snapshot_unchanged_without_bmc_change(self) -> None:
        # Machine.save() may still trigger an update for unrelated reasons (e.g. the serial console), so only the
        # BMC part of the change detection is checked here.
        machine = Machine.objects.get(pk=self.machine.pk)
        self._new_bmc(machine, "11")

        self.assertEqual(machine._original_bmc, machine._primary_bmc_snapshot())
        self.assertEqual(
            machine._original_bmc,
            (
                self.first_bmc.mac,
                self.first_bmc.fqdn,
                self.first_bmc.username,
                self.first_bmc.password,
            ),
        )
