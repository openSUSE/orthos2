"""
Tests for the date validation of the machine reservation form.
"""

import datetime
from unittest import mock

from django.test import TestCase

from orthos2.frontend.forms.reservemachine import ReserveMachineForm


class ReserveMachineFormDateTest(TestCase):
    fixed_today = datetime.date(2031, 3, 10)

    def _until_errors(self, until: datetime.date) -> list:  # type: ignore[type-arg]
        form = ReserveMachineForm(
            {"reason": "testing", "until": until.isoformat(), "permanently": False}
        )
        with mock.patch(
            "orthos2.frontend.forms.reservemachine.timezone.localdate",
            return_value=self.fixed_today,
        ):
            form.is_valid()
        return list(form.errors.get("until", []))

    def test_form_uses_local_date(self) -> None:
        self.assertEqual(
            self._until_errors(self.fixed_today),
            ["Reservation date must be in the future (min. 1 day)."],
        )
        self.assertEqual(
            self._until_errors(self.fixed_today + datetime.timedelta(days=1)), []
        )
        self.assertEqual(
            self._until_errors(self.fixed_today + datetime.timedelta(days=91)),
            ["Reservation period is limited (max. 90 days)."],
        )
