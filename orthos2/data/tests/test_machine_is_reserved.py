"""Tests for Machine.is_reserved() and releasing machines whose reservation has ended."""

import datetime
from typing import Optional

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from orthos2.data.exceptions import ReleaseException
from orthos2.data.models import Machine


class MachineIsReservedTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        self.user = User.objects.create_user("holder", password="x")
        self.machine = Machine.objects.get(pk=2)
        self.now = timezone.now()

    def _reserve(
        self, until: Optional[datetime.datetime], permanently: bool = False
    ) -> Machine:
        Machine.objects.filter(pk=self.machine.pk).update(
            reserved_by=self.user,
            reserved_until=until,
            reserved_permanently=permanently,
            reserved_reason="testing",
            reserved_at=self.now,
        )
        return Machine.objects.get(pk=self.machine.pk)

    def test_not_reserved(self) -> None:
        self.assertFalse(self.machine.is_reserved())

    def test_running_reservation_is_reserved(self) -> None:
        machine = self._reserve(self.now + datetime.timedelta(hours=1))
        self.assertTrue(machine.is_reserved())

    def test_ended_reservation_is_not_reserved(self) -> None:
        machine = self._reserve(self.now - datetime.timedelta(minutes=1))
        self.assertFalse(machine.is_reserved())

    def test_permanent_reservation_is_reserved(self) -> None:
        machine = self._reserve(None, permanently=True)
        self.assertTrue(machine.is_reserved())

    def test_reservation_without_end_is_reserved(self) -> None:
        machine = self._reserve(None)
        self.assertTrue(machine.is_reserved())

    def test_release_of_free_machine_raises(self) -> None:
        with self.assertRaises(ReleaseException):
            self.machine.release(self.user)
