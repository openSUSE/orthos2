"""
Tests for the BMC helper functions.
"""

from typing import Optional

from django.test import TestCase

from orthos2.data.models import BMC, Domain, Enclosure, Machine, RemotePowerType, System
from orthos2.utils.bmc import bmc_users, is_shared


class BMCUsersTests(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.enclosure = Enclosure.objects.get(name="test")
        self.machine_a = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine_b = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.machine_a.bmcs.all().delete()
        self.machine_b.bmcs.all().delete()
        self.domain = Domain.objects.get(pk=self.machine_a.fqdn_domain_id)
        self.domain.cobbler_server = self.machine_a
        self.domain.save()
        self.bmc = BMC.objects.create(
            enclosure=self.enclosure,
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=self.fence_agent,
        )

    def _machine_bmc(self, machine: Machine, suffix: str) -> BMC:
        return BMC.objects.create(
            machine=machine,
            fqdn=f"bmc-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:DD:00:{suffix}",
            fence_agent=self.fence_agent,
        )

    def _server_id(self) -> Optional[int]:
        return self.domain.cobbler_server_id

    def test_users_of_enclosure_bmc(self) -> None:
        users = bmc_users(self.bmc)

        server_id = self._server_id()
        assert server_id is not None
        self.assertEqual(list(users.keys()), [server_id])
        self.assertEqual(
            {machine.pk for machine in users[server_id]},
            {self.machine_a.pk, self.machine_b.pk},
        )

    def test_users_ignore_machines_with_own_bmc(self) -> None:
        self._machine_bmc(self.machine_b, "01")

        users = bmc_users(self.bmc)

        self.assertEqual(
            [machine.pk for machine in users[self.machine_a.pk]], [self.machine_a.pk]
        )

    def test_users_ignore_inactive_machines(self) -> None:
        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)

        users = bmc_users(self.bmc)

        self.assertEqual(
            [machine.pk for machine in users[self.machine_a.pk]], [self.machine_a.pk]
        )

    def test_users_ignore_machines_whose_system_forbids_bmc(self) -> None:
        System.objects.filter(name="BareMetal").update(allowBMC=False)

        self.assertEqual(bmc_users(self.bmc), {})

    def test_users_ignore_machines_without_cobbler_server(self) -> None:
        self.domain.cobbler_server = None
        self.domain.save()

        self.assertEqual(bmc_users(self.bmc), {})

    def test_users_grouped_by_cobbler_server(self) -> None:
        other_domain = Domain.objects.create(
            name="sub.orthos2.test",
            ip_v4="192.168.7.0",
            ip_v6="2001:db8:7::",
            dynamic_range_v4_start="192.168.7.200",
            dynamic_range_v4_end="192.168.7.250",
            dynamic_range_v6_start="2001:db8:7::200",
            dynamic_range_v6_end="2001:db8:7::250",
            cobbler_server=self.machine_b,
        )
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        users = bmc_users(self.bmc)

        self.assertEqual(
            {server: [m.pk for m in machines] for server, machines in users.items()},
            {
                self.machine_a.pk: [self.machine_a.pk],
                self.machine_b.pk: [self.machine_b.pk],
            },
        )

    def test_is_shared_needs_two_users(self) -> None:
        server_id = self._server_id()
        assert server_id is not None
        self.assertTrue(is_shared(self.bmc, server_id))

        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)

        self.assertFalse(is_shared(self.bmc, server_id))
        self.assertFalse(is_shared(self.bmc, server_id + 1000))

    def test_machine_bmc_has_its_owner_as_user(self) -> None:
        own_bmc = self._machine_bmc(self.machine_b, "02")

        users = bmc_users(own_bmc)
        server_id = self._server_id()
        assert server_id is not None

        self.assertEqual(users, {server_id: [self.machine_b]})
        self.assertFalse(is_shared(own_bmc, server_id))
