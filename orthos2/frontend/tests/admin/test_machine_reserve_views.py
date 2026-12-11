"""Tests for the machine_reserve frontend view."""

import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orthos2.data.models import BMC, Machine, ServerConfig


class MachineReserveViewTest(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.machine = Machine.objects.get(pk=1)
        if hasattr(self.machine, "bmc"):
            BMC.objects.filter(machine=self.machine).delete()

    def test_superuser_get_shows_cancel_link_to_machine_detail(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:reserve_machine", kwargs={"id": self.machine.pk})
        response = self.client.get(url)
        assert response.status_code == 200
        self.assertContains(response, "Cancel")
        self.assertContains(
            response, reverse("frontend:detail", kwargs={"id": self.machine.pk})
        )


class MachineReserveNextServerViewTest(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.machine = Machine.objects.get(pk=1)
        BMC.objects.filter(machine=self.machine).delete()
        self.domain = self.machine.fqdn_domain
        self.domain.enable_v4 = True
        self.domain.enable_v6 = True
        self.domain.save()
        self.url = reverse("frontend:reserve_machine", kwargs={"id": self.machine.pk})
        self.until = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
        self.client.force_login(User.objects.get(username="user"))

    def _post(self, **extra: str) -> None:
        self.client.post(
            self.url, {"reason": "boot test", "until": self.until, **extra}
        )
        self.machine.refresh_from_db()

    def test_form_shows_both_fields(self) -> None:
        response = self.client.get(self.url)
        self.assertContains(response, "Next server (IPv4)")
        self.assertContains(response, "Next server (IPv6)")
        self.assertNotContains(response, 'disabled="disabled"')

    def test_reserve_with_next_server_and_reset(self) -> None:
        self._post(next_server_v4="192.0.2.5", next_server_v6="2001:db8::5")
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.5")
        self.assertEqual(self.machine.reserved_next_server_v6, "2001:db8::5")

        response = self.client.get(self.url)
        self.assertContains(response, "192.0.2.5")

        self._post()
        self.assertIsNone(self.machine.reserved_next_server_v4)
        self.assertIsNone(self.machine.reserved_next_server_v6)

    def test_invalid_address_is_rejected(self) -> None:
        self._post(next_server_v4="127.0.0.1")
        self.assertFalse(self.machine.is_reserved())
        response = self.client.post(
            self.url,
            {"reason": "x", "until": self.until, "next_server_v6": "192.0.2.5"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Machine.objects.get(pk=1).is_reserved())

    def test_single_family_network(self) -> None:
        self.domain.enable_v6 = False
        self.domain.save()
        response = self.client.get(self.url)
        self.assertContains(response, "IPv6 is not enabled in this network.")
        self._post(next_server_v6="2001:db8::5")
        self.assertFalse(self.machine.is_reserved())
        self._post(next_server_v4="192.0.2.5")
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.5")
