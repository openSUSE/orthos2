"""
Tests for the next server override that is bound to a machine reservation.
"""

import datetime
from typing import Any, Dict, List
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from orthos2.data.exceptions import ReserveException
from orthos2.data.models import BMC, Machine, ServerConfig


class ReservedNextServerTest(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        BMC.objects.filter(machine=self.machine).delete()
        self.machine = Machine.objects.get(pk=self.machine.pk)
        self.superuser = User.objects.get(username="superuser")
        self.user = User.objects.get(username="user")
        self.other_user = User.objects.create_user(username="other", password="x")
        self.until = datetime.date.today() + datetime.timedelta(days=7)
        self.domain = self.machine.fqdn_domain
        self.domain.enable_v4 = True
        self.domain.enable_v6 = True

    def _reserve(self, user: User, **kwargs: Any) -> None:
        self.machine.reserve("testing", self.until, user=user, **kwargs)
        self.machine.refresh_from_db()

    def test_reserve_sets_both_addresses(self) -> None:
        self._reserve(
            self.user, next_server_v4="192.0.2.10", next_server_v6="2001:db8::10"
        )
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.10")
        self.assertEqual(self.machine.reserved_next_server_v6, "2001:db8::10")

    def test_extension_changes_and_resets(self) -> None:
        self._reserve(
            self.user, next_server_v4="192.0.2.10", next_server_v6="2001:db8::10"
        )
        self._reserve(self.user, next_server_v4="192.0.2.11", next_server_v6="")
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.11")
        self.assertIsNone(self.machine.reserved_next_server_v6)
        self._reserve(self.user)
        self.assertIsNone(self.machine.reserved_next_server_v4)

    def test_release_clears_override_but_keeps_admin_tftp_server(self) -> None:
        tftp = Machine.objects.exclude(pk=self.machine.pk).first()
        self.machine.tftp_server = tftp
        self.machine.save()
        self._reserve(self.user, next_server_v4="192.0.2.10")

        self.machine.release(user=self.user)
        self.machine.refresh_from_db()

        self.assertIsNone(self.machine.reserved_next_server_v4)
        self.assertIsNone(self.machine.reserved_next_server_v6)
        self.assertEqual(self.machine.tftp_server, tftp)

    def test_foreign_user_cannot_change_reservation(self) -> None:
        self._reserve(self.user, next_server_v4="192.0.2.10")
        with self.assertRaises(Exception):
            self.machine.reserve(
                "hijack", self.until, user=self.other_user, next_server_v4="192.0.2.99"
            )
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.10")

    def test_superuser_can_change_and_reset(self) -> None:
        self._reserve(self.user, next_server_v4="192.0.2.10")
        self._reserve(
            self.superuser,
            reserve_for_user=self.user,
            next_server_v4="192.0.2.12",
        )
        self.assertEqual(self.machine.reserved_next_server_v4, "192.0.2.12")
        self._reserve(self.superuser, reserve_for_user=self.user)
        self.assertIsNone(self.machine.reserved_next_server_v4)

    def test_invalid_addresses_rejected(self) -> None:
        cases: List[Dict[str, Any]] = [
            {"next_server_v4": "not-an-ip"},
            {"next_server_v4": "2001:db8::1"},
            {"next_server_v6": "192.0.2.1"},
            {"next_server_v4": "0.0.0.0"},
            {"next_server_v4": "127.0.0.1"},
            {"next_server_v4": "224.0.0.1"},
            {"next_server_v6": "::1"},
            {"next_server_v6": "fe80::1"},
            {"next_server_v6": "ff02::1"},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(ReserveException):
                self.machine.reserve("x", self.until, user=self.user, **kwargs)
        self.machine.refresh_from_db()
        self.assertFalse(self.machine.is_reserved())

    def test_disabled_family_rejected(self) -> None:
        domain = self.machine.fqdn_domain
        domain.enable_v6 = False
        domain.save()
        with self.assertRaises(ReserveException):
            self.machine.reserve(
                "x", self.until, user=self.user, next_server_v6="2001:db8::10"
            )
        self.machine.reserve(
            "x", self.until, user=self.user, next_server_v4="192.0.2.10"
        )

    def test_override_change_triggers_dhcp_sync(self) -> None:
        with (
            mock.patch("orthos2.data.signals.signal_cobbler_sync_dhcp.send") as sync,
            mock.patch(
                "orthos2.data.signals.signal_cobbler_machine_update.send"
            ) as update,
        ):
            self._reserve(self.user, next_server_v4="192.0.2.10")
            self.assertTrue(sync.called)
            self.assertTrue(update.called)
            sync.reset_mock()
            update.reset_mock()
            self.machine = Machine.objects.get(pk=self.machine.pk)
            self._reserve(self.user, next_server_v4="192.0.2.10")
            self.assertFalse(sync.called)
