from django.contrib.auth.models import User
from django.urls import reverse  # type: ignore
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from orthos2.data.models import BMC, Machine, ServerConfig


class ReserveNextServerAPITest(APITestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.user = User.objects.create_user(username="reserver", password="x")
        token, _ = Token.objects.get_or_create(user=self.user)
        # The GET form requires a real token (request.auth), not just force_authenticate.
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self.machine = Machine.objects.get(pk=1)
        BMC.objects.filter(machine=self.machine).delete()
        domain = self.machine.fqdn_domain
        domain.enable_v4 = True
        domain.enable_v6 = True
        domain.save()
        self.url = reverse("api:reserve_post", kwargs={"id": self.machine.pk})

    def _post(self, **form: object) -> dict:  # type: ignore[type-arg]
        data = {"username": "reserver", "reason": "boot", "until": 3, **form}
        response = self.client.post(self.url, {"form": data}, format="json")
        self.machine.refresh_from_db()
        return response.json()  # type: ignore[no-any-return]

    def test_get_form_offers_next_server_fields(self) -> None:
        response = self.client.get(
            reverse("api:reserve_get") + "?fqdn=" + self.machine.fqdn
        )
        body = response.json()
        self.assertIn("next_server_v4", body["header"]["order"])
        self.assertIn("next_server_v6", body["header"]["order"])

    def test_get_form_hides_disabled_family(self) -> None:
        domain = self.machine.fqdn_domain
        domain.enable_v6 = False
        domain.save()
        response = self.client.get(
            reverse("api:reserve_get") + "?fqdn=" + self.machine.fqdn
        )
        order = response.json()["header"]["order"]
        self.assertIn("next_server_v4", order)
        self.assertNotIn("next_server_v6", order)

    def test_reserve_sets_and_resets(self) -> None:
        self._post(next_server_v4="192.0.2.7", next_server_v6="2001:db8::7")
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.7")
        self.assertEqual(self.machine.reserved_next_server_v6, "2001:db8::7")
        self._post(next_server_v4="")
        self.assertIsNone(self.machine.reserved_next_server_v4)
        self.assertIsNone(self.machine.reserved_next_server_v6)

    def test_invalid_and_disabled_family_rejected(self) -> None:
        self._post(next_server_v4="999.1.1.1")
        self.assertFalse(self.machine.is_reserved())
        domain = self.machine.fqdn_domain
        domain.enable_v6 = False
        domain.save()
        self._post(next_server_v6="2001:db8::7")
        self.assertFalse(self.machine.is_reserved())

    def test_other_user_cannot_change_reservation(self) -> None:
        self._post(next_server_v4="192.0.2.7")
        other = User.objects.create_user(username="other", password="x")
        token, _ = Token.objects.get_or_create(user=other)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self._post(username="other", next_server_v4="192.0.2.99")
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.7")
        self.assertEqual(self.machine.reserved_by, self.user)

    def test_reserve_invalid_until_returns_error(self) -> None:
        for until in ("abc", None, 10**10):
            with self.subTest(until=until):
                body = self._post(until=until)
                self.assertEqual(body["data"]["type"], "ERROR")
                self.assertEqual(body["data"]["message"], "Data format is invalid!")
                self.assertFalse(self.machine.is_reserved())
