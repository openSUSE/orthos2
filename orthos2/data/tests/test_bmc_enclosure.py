"""
Tests for BMCs that are owned by an enclosure.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from orthos2.data.models import (
    BMC,
    Enclosure,
    Machine,
    RemotePower,
    RemotePowerType,
    System,
)


class EnclosureBMCTests(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.enclosure = Enclosure.objects.get(name="test")
        self.machine = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine.bmcs.all().delete()
        self.other_machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.other_machine.bmcs.all().delete()
        RemotePower.objects.all().delete()

    def _new_enclosure_bmc(self, suffix: str, **kwargs: object) -> BMC:
        bmc = BMC(
            enclosure=self.enclosure,
            fqdn=f"fsp-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:EE:00:{suffix}",
            fence_agent=self.fence_agent,
            **kwargs,  # type: ignore[arg-type]
        )
        bmc.save()
        return bmc

    def _new_machine_bmc(self, machine: Machine, suffix: str) -> BMC:
        bmc = BMC(
            machine=machine,
            fqdn=f"bmc-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:DD:00:{suffix}",
            fence_agent=self.fence_agent,
        )
        bmc.save()
        return bmc

    def test_enclosure_bmc_used_when_machine_has_none(self) -> None:
        enclosure_bmc = self._new_enclosure_bmc("01")

        self.assertEqual(self.machine.bmc, enclosure_bmc)
        self.assertTrue(self.machine.has_bmc())
        self.assertIsNone(self.machine.own_bmc)
        self.assertTrue(enclosure_bmc.owner_is_enclosure)

    def test_own_bmc_takes_precedence(self) -> None:
        self._new_enclosure_bmc("02")
        own_bmc = self._new_machine_bmc(self.machine, "02")

        self.assertEqual(self.machine.bmc, own_bmc)
        self.assertEqual(self.machine.own_bmc, own_bmc)
        self.assertEqual(list(self.machine.effective_bmcs()), [own_bmc])
        self.assertFalse(own_bmc.owner_is_enclosure)

    def test_enclosure_bmc_ignored_without_allow_bmc(self) -> None:
        self._new_enclosure_bmc("03")
        System.objects.filter(name="BareMetal").update(allowBMC=False)
        machine = Machine.objects.get(pk=self.machine.pk)

        self.assertIsNone(machine.bmc)
        self.assertFalse(machine.has_bmc())
        self.assertEqual(list(machine.effective_bmcs()), [])

    def test_unsaved_machine_has_no_bmcs(self) -> None:
        machine = Machine()

        self.assertIsNone(machine.own_bmc)
        self.assertEqual(list(machine.effective_bmcs()), [])

    def test_bmc_needs_exactly_one_owner(self) -> None:
        both = BMC(
            machine=self.machine,
            enclosure=self.enclosure,
            fqdn="both.orthos2.test",
            mac="AA:BB:CC:EE:01:01",
            fence_agent=self.fence_agent,
        )
        neither = BMC(
            fqdn="neither.orthos2.test",
            mac="AA:BB:CC:EE:01:02",
            fence_agent=self.fence_agent,
        )

        for bmc in (both, neither):
            with self.subTest(bmc=bmc.fqdn):
                with self.assertRaisesMessage(
                    ValidationError,
                    "A BMC belongs to either a machine or an enclosure.",
                ):
                    bmc.clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    bmc.save()

    def test_first_enclosure_bmc_becomes_primary(self) -> None:
        first = self._new_enclosure_bmc("04")
        second = self._new_enclosure_bmc("05")

        self.assertTrue(first.primary)
        self.assertFalse(second.primary)

    def test_primary_is_tracked_per_owner(self) -> None:
        own_bmc = self._new_machine_bmc(self.machine, "06")
        enclosure_bmc = self._new_enclosure_bmc("06")

        self.assertTrue(own_bmc.primary)
        self.assertTrue(enclosure_bmc.primary)

    def test_new_primary_enclosure_bmc_demotes_old_primary(self) -> None:
        first = self._new_enclosure_bmc("07")
        second = self._new_enclosure_bmc("08", primary=True)

        first.refresh_from_db()
        self.assertFalse(first.primary)
        self.assertTrue(second.primary)

    def test_only_one_primary_per_enclosure(self) -> None:
        self._new_enclosure_bmc("09")
        second = self._new_enclosure_bmc("10")

        with self.assertRaises(IntegrityError), transaction.atomic():
            BMC.objects.filter(pk=second.pk).update(primary=True)

    def test_promote_next_enclosure_bmc_on_delete(self) -> None:
        first = self._new_enclosure_bmc("11")
        second = self._new_enclosure_bmc("12")
        third = self._new_enclosure_bmc("13")

        first.delete()

        second.refresh_from_db()
        third.refresh_from_db()
        self.assertTrue(second.primary)
        self.assertFalse(third.primary)

    def test_deleting_machine_bmc_does_not_promote_enclosure_bmc(self) -> None:
        enclosure_bmc = self._new_enclosure_bmc("14")
        enclosure_bmc.primary = False
        BMC.objects.filter(pk=enclosure_bmc.pk).update(primary=False)
        own_bmc = self._new_machine_bmc(self.machine, "14")

        own_bmc.delete()

        enclosure_bmc.refresh_from_db()
        self.assertFalse(enclosure_bmc.primary)

    def test_deleting_enclosure_deletes_its_bmcs(self) -> None:
        enclosure = Enclosure.objects.create(name="lonely-frame")
        bmc = BMC.objects.create(
            enclosure=enclosure,
            fqdn="lonely-fsp.orthos2.test",
            mac="AA:BB:CC:EE:02:01",
            fence_agent=self.fence_agent,
        )

        enclosure.delete()

        self.assertFalse(BMC.objects.filter(pk=bmc.pk).exists())

    def test_enclosure_bmc_save_creates_no_remotepower(self) -> None:
        self._new_enclosure_bmc("15")

        self.assertFalse(RemotePower.objects.exists())

    def test_str_and_natural_key_of_enclosure_bmc(self) -> None:
        bmc = self._new_enclosure_bmc("16")

        self.assertEqual(str(bmc), "fsp-16.orthos2.test")
        self.assertEqual(bmc.natural_key(), "fsp-16.orthos2.test")

    def test_clean_skips_machine_checks_for_enclosure_bmc(self) -> None:
        bmc = BMC(
            enclosure=self.enclosure,
            fqdn="fsp-17.orthos2.test",
            mac="AA:BB:CC:EE:00:17",
            fence_agent=self.fence_agent,
            ip_address_v4="10.99.99.99",
        )

        bmc.clean()
