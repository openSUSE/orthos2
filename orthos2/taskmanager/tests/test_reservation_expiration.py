"""Tests for the reservation expiration notification and release tasks."""

import datetime
from typing import Optional
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from django.utils.formats import date_format

from orthos2.data.exceptions import ReleaseException
from orthos2.data.models import Machine, ReservationHistory
from orthos2.taskmanager.tasks.notifications import (
    CheckMultipleAccounts,
    CheckReservationExpiration,
    SendReservationInformation,
)

MODULE = "orthos2.taskmanager.tasks.notifications"


class CheckReservationExpirationTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        self.user = User.objects.create_user(
            "reserver", email="reserver@orthos2.test", password="x"
        )
        self.machine = Machine.objects.get(pk=2)
        self.now = timezone.make_aware(datetime.datetime(2030, 6, 15, 12, 0, 0))
        patcher = patch(f"{MODULE}.timezone.now", return_value=self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _reserve(self, until, permanent: bool = False) -> None:
        Machine.objects.filter(pk=self.machine.pk).update(
            reserved_by=self.user,
            reserved_at=self.now - datetime.timedelta(days=1),
            reserved_until=until,
            reserved_reason="testing",
            reserved_permanently=permanent,
        )

    def _run(self) -> tuple[MagicMock, MagicMock]:
        with (
            patch(f"{MODULE}.send_email") as send_email,
            patch.object(Machine, "release") as release,
            patch.object(
                Machine, "get_support_contact", return_value="support@orthos2.test"
            ),
        ):
            CheckReservationExpiration(self.machine.fqdn).execute()
        return send_email, release

    def test_release_when_end_passed_same_day(self) -> None:
        self._reserve(self.now - datetime.timedelta(hours=1))
        send_email, release = self._run()
        release.assert_called_once_with(self.user)
        send_email.assert_not_called()

    def test_no_release_when_end_later_today(self) -> None:
        until = self.now + datetime.timedelta(hours=2)
        self._reserve(until)
        send_email, release = self._run()
        release.assert_not_called()
        send_email.assert_called_once()
        _, subject, message = send_email.call_args.args
        self.assertEqual(subject, f"Reservation of {self.machine.fqdn} expires today")
        from django.utils.formats import date_format

        self.assertIn(
            date_format(timezone.localtime(until), "SHORT_DATETIME_FORMAT"), message
        )

    def test_already_released_row_is_not_released_again(self) -> None:
        # released by the 5 minute task in the meantime
        with (
            patch(f"{MODULE}.send_email") as send_email,
            patch.object(Machine, "release") as release,
        ):
            CheckReservationExpiration(self.machine.fqdn).execute()
        release.assert_not_called()
        send_email.assert_not_called()
        self.assertEqual(ReservationHistory.objects.count(), 0)

    def test_release_goes_through_helper_and_sends_no_mail(self) -> None:
        self._reserve(self.now - datetime.timedelta(hours=1))
        with (
            patch(f"{MODULE}.send_email") as send_email,
            patch(f"{MODULE}.release_machine_if_expired", return_value=True) as helper,
        ):
            CheckReservationExpiration(self.machine.fqdn).execute()
        helper.assert_called_once_with(self.machine.pk)
        send_email.assert_not_called()

    def test_expired_but_not_releasable_sends_no_mail(self) -> None:
        self._reserve(self.now - datetime.timedelta(hours=1))
        Machine.objects.filter(pk=self.machine.pk).update(administrative=True)
        send_email, release = self._run()
        release.assert_not_called()
        send_email.assert_not_called()

    def test_release_exception_from_helper_is_logged_not_raised(self) -> None:
        self._reserve(self.now - datetime.timedelta(hours=1))
        with (
            patch(f"{MODULE}.send_email"),
            patch(
                f"{MODULE}.release_machine_if_expired",
                side_effect=ReleaseException("not reserved"),
            ),
        ):
            CheckReservationExpiration(self.machine.fqdn).execute()

    def test_mails_show_local_time(self) -> None:
        # winter date, so Berlin is CET
        now = timezone.make_aware(datetime.datetime(2030, 12, 10, 12, 0, 0))
        until = timezone.make_aware(datetime.datetime(2030, 12, 15, 14, 0, 0))
        with patch(f"{MODULE}.timezone.now", return_value=now):
            self.now = now
            self._reserve(until)
            send_email, _ = self._run()
        message = send_email.call_args.args[2]
        self.assertIn(
            date_format(timezone.localtime(until), "SHORT_DATETIME_FORMAT"), message
        )
        self.assertNotIn("+00:00", message)
        self.assertIn("14:00", message)

    def test_not_reserved_returns(self) -> None:
        send_email, release = self._run()
        release.assert_not_called()
        send_email.assert_not_called()

    def test_permanent_returns(self) -> None:
        self._reserve(None, permanent=True)
        send_email, release = self._run()
        release.assert_not_called()
        send_email.assert_not_called()

    def test_none_until_no_daily_mail(self) -> None:
        self._reserve(None)
        with self.assertLogs("tasks", level="WARNING") as logs:
            send_email, release = self._run()
        release.assert_not_called()
        send_email.assert_not_called()
        self.assertIn(self.machine.fqdn, "\n".join(logs.output))

    def test_missing_user_logs_without_attributeerror(self) -> None:
        with (
            patch(f"{MODULE}.Machine.objects.get", side_effect=User.DoesNotExist),
            self.assertLogs("tasks", level="ERROR") as logs,
        ):
            CheckReservationExpiration(self.machine.fqdn).execute()
        output = "\n".join(logs.output)
        self.assertIn(self.machine.fqdn, output)
        self.assertNotIn("AttributeError", output)

    def test_mail_days_5_2_1(self) -> None:
        fqdn = self.machine.fqdn
        expected = {
            5: f"Reservation of {fqdn} expires in 5 days",
            2: f"Reservation of {fqdn} expires in 2 days",
            1: f"Reservation of {fqdn} expires tomorrow",
        }
        for days, subject in expected.items():
            with self.subTest(days=days):
                self._reserve(self.now + datetime.timedelta(days=days))
                send_email, release = self._run()
                release.assert_not_called()
                send_email.assert_called_once()
                self.assertEqual(send_email.call_args.args[1], subject)

    def test_no_mail_for_3_4_and_more_than_5_days(self) -> None:
        for days in (3, 4, 6, 30):
            with self.subTest(days=days):
                self._reserve(self.now + datetime.timedelta(days=days))
                send_email, release = self._run()
                release.assert_not_called()
                send_email.assert_not_called()


class SendReservationInformationTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def test_confirmation_mail_shows_local_end_time(self) -> None:
        user = User.objects.create_user("res", email="res@orthos2.test", password="x")
        machine = Machine.objects.get(pk=2)
        until = timezone.make_aware(datetime.datetime(2030, 12, 17, 14, 0, 0))
        Machine.objects.filter(pk=machine.pk).update(
            reserved_by=user, reserved_until=until
        )
        with (
            patch(f"{MODULE}.send_email") as send_email,
            patch.object(
                Machine, "get_support_contact", return_value="support@orthos2.test"
            ),
            patch.object(Machine, "has_serialconsole", return_value=False),
            patch.object(Machine, "has_remotepower", return_value=False),
        ):
            SendReservationInformation(user.pk, machine.fqdn).execute()
        message = send_email.call_args.args[2]
        self.assertIn(
            date_format(timezone.localtime(until), "SHORT_DATETIME_FORMAT"), message
        )
        self.assertIn("14:00", message)
        self.assertNotIn("+00:00", message)


class ConfirmationMailReminderTextTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]
    REMINDER = "another email as reminder one day before"

    def _message(self, until: Optional[datetime.datetime], permanently: bool) -> str:
        user = User.objects.create_user("res", email="res@orthos2.test", password="x")
        machine = Machine.objects.get(pk=2)
        Machine.objects.filter(pk=machine.pk).update(
            reserved_by=user, reserved_until=until, reserved_permanently=permanently
        )
        with (
            patch(f"{MODULE}.send_email") as send_email,
            patch.object(
                Machine, "get_support_contact", return_value="support@orthos2.test"
            ),
            patch.object(Machine, "has_serialconsole", return_value=False),
            patch.object(Machine, "has_remotepower", return_value=False),
        ):
            SendReservationInformation(user.pk, machine.fqdn).execute()
        return str(send_email.call_args.args[2])

    def test_reminder_is_announced_for_reservations_of_two_days_or_more(self) -> None:
        # Pin the clock to midday so the day difference can't flip around midnight.
        now = timezone.make_aware(datetime.datetime(2030, 12, 10, 12, 0, 0))
        with patch("django.utils.timezone.now", return_value=now):
            message = self._message(now + datetime.timedelta(days=2), False)
        self.assertIn(self.REMINDER, message)

    def test_no_reminder_is_announced_for_short_reservations(self) -> None:
        now = timezone.make_aware(datetime.datetime(2030, 12, 10, 12, 0, 0))
        for delta in (datetime.timedelta(hours=3), datetime.timedelta(days=1)):
            with self.subTest(delta=delta):
                Machine.objects.filter(pk=2).update(reserved_by=None)
                User.objects.filter(username="res").delete()
                with patch("django.utils.timezone.now", return_value=now):
                    message = self._message(now + delta, False)
                self.assertNotIn(self.REMINDER, message)
                self.assertIn("the machine reservation ends at", message)

    def test_permanent_reservation_has_no_end_time(self) -> None:
        message = self._message(None, True)
        self.assertIn("The machine reservation is permanent.", message)
        self.assertNotIn("ends at", message)
        self.assertNotIn(self.REMINDER, message)


class CheckMultipleAccountsTest(TestCase):
    def test_missing_user_logs_formatted_id(self) -> None:
        with self.assertLogs("tasks", level="ERROR") as logs:
            CheckMultipleAccounts(987654).execute()
        self.assertEqual(logs.records[0].getMessage(), "User not found: id=987654")
