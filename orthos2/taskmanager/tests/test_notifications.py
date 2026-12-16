"""Tests for the notification tasks."""

from typing import Any, Dict
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from orthos2.data.models import ServerConfig
from orthos2.data.models.machine import Machine
from orthos2.taskmanager.tasks.notifications import SendMachineStatusChange

UP = {
    "up": True,
    "ipv4": "reachable",
    "ipv6": "unreachable",
    "ssh": True,
    "login": True,
}
DOWN = {
    "up": False,
    "ipv4": "unreachable",
    "ipv6": "unreachable",
    "ssh": False,
    "login": False,
}
CHECKED_AT = "2026-12-14T03:00:00+00:00"


class SendMachineStatusChangeTest(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        self.user = User.objects.create_user(
            username="reserver", email="reserver@orthos2.test", password="secret"
        )
        self.machine = Machine.objects.get(pk=2)
        Machine.objects.filter(pk=self.machine.pk).update(reserved_by=self.user)

    def _execute(self, old: Dict[str, Any], new: Dict[str, Any]) -> MagicMock:
        with patch(
            "orthos2.taskmanager.tasks.notifications.send_email"
        ) as send_email_mock:
            SendMachineStatusChange(self.machine.fqdn, old, new, CHECKED_AT).execute()
        return send_email_mock

    def test_down_mail_goes_to_reserving_user(self) -> None:
        # Arrange & Act
        send_email_mock = self._execute(UP, DOWN)

        # Assert
        send_email_mock.assert_called_once()
        to_addr, subject, message = send_email_mock.call_args.args
        self.assertEqual(to_addr, "reserver@orthos2.test")
        self.assertEqual(subject, "testsys.orthos2.test is down")
        self.assertIn("Hi reserver,", message)
        self.assertIn("Ping (IPv4): reachable -> unreachable", message)
        self.assertIn("Ping (IPv6): unreachable -> unreachable", message)
        self.assertIn("SSH:         yes -> no", message)
        self.assertIn("Login:       yes -> no", message)
        self.assertIn(
            "{}/machine/{}".format(settings.BASE_URL, self.machine.pk), message
        )
        self.assertIn("2026-12-14", message)

    def test_up_mail_has_up_again_subject(self) -> None:
        # Arrange & Act
        send_email_mock = self._execute(DOWN, UP)

        # Assert
        send_email_mock.assert_called_once()
        _to_addr, subject, message = send_email_mock.call_args.args
        self.assertEqual(subject, "testsys.orthos2.test is up again")
        self.assertIn("Ping (IPv4): unreachable -> reachable", message)

    def test_no_mail_when_machine_is_no_longer_reserved(self) -> None:
        # Arrange
        Machine.objects.filter(pk=self.machine.pk).update(reserved_by=None)

        # Act
        send_email_mock = self._execute(UP, DOWN)

        # Assert
        send_email_mock.assert_not_called()

    def test_no_mail_when_machine_does_not_exist(self) -> None:
        # Arrange & Act
        with patch(
            "orthos2.taskmanager.tasks.notifications.send_email"
        ) as send_email_mock:
            SendMachineStatusChange(
                "missing.orthos2.test", UP, DOWN, CHECKED_AT
            ).execute()

        # Assert
        send_email_mock.assert_not_called()
