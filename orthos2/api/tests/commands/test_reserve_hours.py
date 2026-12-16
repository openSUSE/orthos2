import datetime
from typing import Any, Dict
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.urls import reverse  # type: ignore
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from orthos2.data.models import BMC, Machine, ServerConfig

BERLIN = ZoneInfo("Europe/Berlin")


class ReserveUntilHoursAPITest(APITestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.user = User.objects.create_user(username="reserver", password="x")
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self.machine = Machine.objects.get(pk=1)
        BMC.objects.filter(machine=self.machine).delete()
        self.url = reverse("api:reserve_post", kwargs={"id": self.machine.pk})

    def _post(self, **form: Any) -> Dict[str, Any]:
        data = {"username": "reserver", "reason": "boot", **form}
        response = self.client.post(self.url, {"form": data}, format="json")
        self.machine.refresh_from_db()
        return response.json()  # type: ignore[no-any-return]

    def _at(
        self, year: int, month: int, day: int, hour: int = 0, minute: int = 0
    ) -> Any:
        """Patch the current time to the given local Berlin time."""
        fixed = datetime.datetime(year, month, day, hour, minute, tzinfo=BERLIN)
        return mock.patch("django.utils.timezone.now", return_value=fixed)

    def _assert_error(self, body: Dict[str, Any], message: str) -> None:
        self.assertEqual(body["data"]["type"], "ERROR")
        self.assertEqual(body["data"]["message"], message)
        self.assertFalse(self.machine.is_reserved())

    def test_reserve_until_hours_rounds_up(self) -> None:
        with self._at(2031, 3, 10, 10, 20):
            body = self._post(until_hours=1)
        self.assertEqual(body["data"]["message"], "OK.")
        self.assertEqual(
            self.machine.reserved_until,
            datetime.datetime(2031, 3, 10, 12, 0, tzinfo=BERLIN),
        )

    def test_reserve_until_hours_exact_hour_stays(self) -> None:
        with self._at(2031, 3, 10, 10, 0):
            body = self._post(until_hours="2")
        self.assertEqual(body["data"]["message"], "OK.")
        self.assertEqual(
            self.machine.reserved_until,
            datetime.datetime(2031, 3, 10, 12, 0, tzinfo=BERLIN),
        )

    def test_reserve_until_hours_dst(self) -> None:
        # DST switch on 2031-03-30: 21:30 CET + 5h = 01:30 UTC, rounded up to 02:00 UTC = 04:00 CEST.
        expected = datetime.datetime(2031, 3, 30, 2, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(expected.astimezone(BERLIN).hour, 4)
        with self._at(2031, 3, 29, 21, 30):
            body = self._post(until_hours=5)
        self.assertEqual(body["data"]["message"], "OK.")
        self.assertEqual(self.machine.reserved_until, expected)

    def test_reserve_until_hours_empty_until_accepted(self) -> None:
        for until in (None, ""):
            with self.subTest(until=until):
                with self._at(2031, 3, 10, 10, 20):
                    body = self._post(until=until, until_hours=3)
                self.assertEqual(body["data"]["message"], "OK.")
                self.assertEqual(
                    self.machine.reserved_until,
                    datetime.datetime(2031, 3, 10, 14, 0, tzinfo=BERLIN),
                )
                self.machine.reserved_until = None
                self.machine.reserved_by = None
                self.machine.save()

    def test_reserve_until_hours_and_until_rejected(self) -> None:
        body = self._post(until=3, until_hours=3)
        self._assert_error(
            body, "Specify either 'until' (days) or 'until_hours', not both."
        )

    def test_reserve_until_hours_invalid(self) -> None:
        for value in (0, -1, "x", "", None, 1.5, True, "1.5", [], 10**9, 10**30):
            with self.subTest(until_hours=value):
                with self._at(2031, 3, 10, 10, 20):
                    body = self._post(until=None, until_hours=value)
                self.assertEqual(body["data"]["type"], "ERROR")
                self.assertFalse(self.machine.is_reserved())
                if value not in (10**9, 10**30):
                    self.assertEqual(body["data"]["message"], "Data format is invalid!")

    def test_reserve_until_hours_over_90_days_rejected(self) -> None:
        with self._at(2031, 3, 10, 10, 20):
            body = self._post(until_hours=24 * 91)
        self.assertEqual(body["data"]["type"], "ERROR")
        self.assertIn("max. 90 days", body["data"]["message"])
        self.assertFalse(self.machine.is_reserved())

    def test_reserve_days_unchanged(self) -> None:
        body = self._post(until=3)
        self.assertEqual(body["data"]["message"], "OK.")
        until = self.machine.reserved_until.astimezone(BERLIN)  # type: ignore[union-attr]
        self.assertEqual((until.hour, until.minute), (23, 59))

    def test_reserve_neither_given_invalid(self) -> None:
        self._assert_error(self._post(), "Data format is invalid!")

    def test_permanently_non_superuser_rejected(self) -> None:
        body = self._post(permanently=True, until_hours=3)
        self._assert_error(body, "Permanent reservation is not allowed.")

    def test_permanently_superuser_wins(self) -> None:
        self.user.is_superuser = True
        self.user.save()
        body = self._post(permanently=True, until_hours=3)
        self.assertEqual(body["data"]["message"], "OK.")
        self.assertIsNone(self.machine.reserved_until)
        self.assertTrue(self.machine.is_reserved())

    def test_form_dict_contains_until_hours(self) -> None:
        response = self.client.get(
            reverse("api:reserve_get") + "?fqdn=" + self.machine.fqdn
        )
        body = response.json()
        order = body["header"]["order"]
        fields = body["data"]
        self.assertEqual(order.index("until_hours"), order.index("until") + 1)
        self.assertNotIn("until_hour", order)
        self.assertEqual(
            fields["until_hours"],
            {
                "type": "INTEGER",
                "prompt": "Duration (hours, instead of days)",
                "required": False,
            },
        )
        self.assertNotIn("until_hour", fields)
        self.assertEqual(fields["until"]["prompt"], "Duration (days)")
