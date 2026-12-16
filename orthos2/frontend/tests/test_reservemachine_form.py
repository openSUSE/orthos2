"""
Tests for the date validation of the machine reservation form.
"""

import datetime
from typing import Optional
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone

from orthos2.frontend.forms.reservemachine import ReserveMachineForm


def berlin(
    year: int,
    month: int,
    day: int,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
    microsecond: int = 0,
) -> datetime.datetime:
    return timezone.make_aware(
        datetime.datetime(year, month, day, hour, minute, second, microsecond),
        ZoneInfo("Europe/Berlin"),
    )


class ReserveMachineFormDateTest(TestCase):
    # 2031-03-10 12:30 Berlin, no DST change near the tested range
    fixed_now = berlin(2031, 3, 10, 12, 30)
    fixed_today = datetime.date(2031, 3, 10)

    def _form(
        self,
        until: datetime.date,
        hour: Optional[int] = None,
        now: Optional[datetime.datetime] = None,
    ) -> ReserveMachineForm:
        data = {"reason": "testing", "until": until.isoformat(), "permanently": False}
        if hour is not None:
            data["until_hour"] = str(hour)
        form = ReserveMachineForm(data)
        with mock.patch(
            "django.utils.timezone.now", return_value=now or self.fixed_now
        ):
            form.is_valid()
        return form

    def _until_errors(
        self,
        until: datetime.date,
        hour: Optional[int] = None,
        now: Optional[datetime.datetime] = None,
    ) -> list:  # type: ignore[type-arg]
        return list(self._form(until, hour, now).errors.get("until", []))

    def test_form_uses_local_date(self) -> None:
        # 23:30 UTC on the 10th is already 00:30 on the 11th in Berlin
        now = datetime.datetime(2031, 3, 10, 23, 30, tzinfo=datetime.timezone.utc)
        local_today = datetime.date(2031, 3, 11)
        self.assertEqual(
            self._until_errors(datetime.date(2031, 3, 10), now=now),
            ["Reservation end must be at least 1 hour in the future."],
        )
        self.assertEqual(self._until_errors(local_today, now=now), [])
        self.assertEqual(
            self._until_errors(local_today + datetime.timedelta(days=90), now=now), []
        )
        self.assertEqual(
            self._until_errors(local_today + datetime.timedelta(days=91), now=now),
            ["Reservation period is limited (max. 90 days)."],
        )

    def test_form_date_only_is_end_of_day(self) -> None:
        form = self._form(self.fixed_today)
        self.assertEqual(form.errors, {})
        end = form.cleaned_data["until"]
        self.assertTrue(timezone.is_aware(end))
        self.assertEqual(
            end,
            berlin(2031, 3, 10, 23, 59, 59, 999999),
        )

    def test_form_with_hour(self) -> None:
        form = self._form(datetime.date(2031, 3, 11), hour=14)
        self.assertEqual(form.errors, {})
        self.assertEqual(form.cleaned_data["until"], berlin(2031, 3, 11, 14))
        self.assertEqual(form.cleaned_data["until_hour"], 14)

    def test_form_min_one_hour(self) -> None:
        self.assertEqual(
            self._until_errors(self.fixed_today, hour=13),
            ["Reservation end must be at least 1 hour in the future."],
        )
        # accepted on the full hour and a few microseconds after it
        full_hour = berlin(2031, 3, 10, 12)
        self.assertEqual(self._until_errors(self.fixed_today, 13, full_hour), [])
        later = full_hour + datetime.timedelta(microseconds=500)
        self.assertEqual(self._until_errors(self.fixed_today, 13, later), [])
        self.assertEqual(
            self._until_errors(self.fixed_today, 12, later),
            ["Reservation end must be at least 1 hour in the future."],
        )

    def test_form_max_90_days_with_hour(self) -> None:
        last_day = self.fixed_today + datetime.timedelta(days=90)
        self.assertEqual(self._until_errors(last_day, hour=23), [])
        self.assertEqual(self._until_errors(last_day), [])
        self.assertEqual(
            self._until_errors(last_day + datetime.timedelta(days=1), hour=0),
            ["Reservation period is limited (max. 90 days)."],
        )

    def test_form_initial_hour_on_extend(self) -> None:
        form = ReserveMachineForm(until=berlin(2031, 3, 11, 14))
        self.assertEqual(form.fields["until_hour"].initial, 14)
        self.assertEqual(form.fields["until"].initial, "2031-03-11")
        end_of_day = berlin(2031, 3, 11, 23, 59, 59, 999999)
        form = ReserveMachineForm(until=end_of_day)
        self.assertIsNone(form.fields["until_hour"].initial)
        self.assertEqual(form.fields["until"].initial, "2031-03-11")
        form = ReserveMachineForm(until=datetime.date(2031, 3, 11))
        self.assertIsNone(form.fields["until_hour"].initial)

    def test_form_initial_from_utc_aware_datetime(self) -> None:
        # the database returns UTC datetimes, the form must show local values (CET)
        utc = datetime.timezone.utc
        form = ReserveMachineForm(
            until=datetime.datetime(2031, 3, 11, 13, 0, tzinfo=utc)
        )
        self.assertEqual(form.fields["until"].initial, "2031-03-11")
        self.assertEqual(form.fields["until_hour"].initial, 14)
        form = ReserveMachineForm(
            until=datetime.datetime(2031, 3, 11, 23, 0, tzinfo=utc)
        )
        self.assertEqual(form.fields["until"].initial, "2031-03-12")
        self.assertEqual(form.fields["until_hour"].initial, 0)
