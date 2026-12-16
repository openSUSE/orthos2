"""Tests for the ReleaseExpiredReservations task and its scheduling in the executer."""

import datetime
from typing import Any, List
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from orthos2.data.exceptions import ReleaseException
from orthos2.data.models import (
    Architecture,
    Machine,
    ReservationHistory,
    ServerConfig,
    System,
)
from orthos2.taskmanager.executer import TaskExecuter
from orthos2.taskmanager.models import SingleTask
from orthos2.taskmanager.tasks.reservations import (
    ReleaseExpiredReservations,
    release_machine_if_expired,
)


class ReservationTestBase(TestCase):
    fixtures = ["orthos2/data/fixtures/tests/test_domain_orthos2test.json"]

    def setUp(self) -> None:
        self.user = User.objects.create_user(
            "reserver", email="reserver@orthos2.test", password="x"
        )
        self.now = timezone.now()
        patcher = patch("django.utils.timezone.now", return_value=self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _machine(self, name: str, system: Any = None) -> Machine:
        return Machine.objects.create(
            fqdn=f"{name}.orthos2.test",
            system=system or System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
        )

    def _reserve(
        self,
        name: str,
        until: Any,
        permanent: bool = False,
        by: Any = "user",
        system: Any = None,
    ) -> Machine:
        pk = self._machine(name, system).pk
        Machine.objects.filter(pk=pk).update(
            reserved_by=self.user if by == "user" else by,
            reserved_at=self.now - datetime.timedelta(days=1),
            reserved_until=until,
            reserved_reason="testing",
            reserved_permanently=permanent,
        )
        return Machine.objects.get(pk=pk)


class ExpiredReservationReleaseTest(ReservationTestBase):
    def test_machine_with_ended_reservation_can_be_released(self) -> None:
        machine = self._reserve("ended", self.now - datetime.timedelta(minutes=1))
        self.assertFalse(machine.is_reserved())

        machine.release(self.user)

        machine.refresh_from_db()
        self.assertIsNone(machine.reserved_by)
        self.assertEqual(ReservationHistory.objects.filter(machine=machine).count(), 1)


class ReleaseExpiredReservationsTest(ReservationTestBase):
    def _run(self, side_effect: Any = None) -> Any:
        with patch.object(Machine, "release", side_effect=side_effect) as release:
            result = ReleaseExpiredReservations().execute()
        return result, release

    def test_releases_only_expired_non_permanent(self) -> None:
        expired = self._reserve("expired", self.now - datetime.timedelta(minutes=1))
        self._reserve("future", self.now + datetime.timedelta(hours=1))
        self._reserve(
            "permanent", self.now - datetime.timedelta(days=1), permanent=True
        )
        self._reserve("noend", None)
        self._reserve("noone", self.now - datetime.timedelta(hours=1), by=None)

        result, release = self._run()

        release.assert_called_once_with(self.user)
        self.assertEqual(result, {"released": [expired.fqdn]})

    def test_skips_administrative(self) -> None:
        past = self.now - datetime.timedelta(hours=1)
        machine = self._reserve("adminmachine", past)
        Machine.objects.filter(pk=machine.pk).update(administrative=True)
        other = self._reserve("normal", past)
        admin_system = System.objects.create(name="AdminSystem", administrative=True)
        self._reserve("adminsystem", past, system=admin_system)

        result, release = self._run()

        self.assertEqual(result, {"released": [other.fqdn]})
        release.assert_called_once()

    def test_one_failure_does_not_stop_others(self) -> None:
        first = self._reserve("first", self.now - datetime.timedelta(hours=1))
        second = self._reserve("second", self.now - datetime.timedelta(hours=1))
        third = self._reserve("third", self.now - datetime.timedelta(hours=1))
        calls: List[Any] = []

        def release(user: Any) -> None:
            calls.append(user)
            if len(calls) == 1:
                raise RuntimeError("vm deletion failed")
            if len(calls) == 2:
                raise ReleaseException("already released")

        with patch.object(Machine, "release", autospec=True) as mocked:
            mocked.side_effect = lambda machine, user: release(user)
            result = ReleaseExpiredReservations().execute()

        self.assertEqual(len(calls), 3)
        self.assertEqual(len(result["released"]), 1)
        self.assertTrue(
            set(result["released"]) <= {first.fqdn, second.fqdn, third.fqdn}
        )


class ReleaseMachineIfExpiredTest(ReservationTestBase):
    """Tests of the shared helper against real database rows (no mocked release)."""

    def _history(self, machine: Machine) -> int:
        return ReservationHistory.objects.filter(machine=machine).count()

    def test_releases_exactly_once_when_called_twice(self) -> None:
        machine = self._reserve("twice", self.now - datetime.timedelta(minutes=1))
        Machine.objects.filter(pk=machine.pk).update(autoreinstall=False)
        with patch.object(Machine, "update_motd", autospec=True) as motd:
            first = release_machine_if_expired(machine.pk)
            second = release_machine_if_expired(machine.pk)
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(self._history(machine), 1)
        self.assertEqual(motd.call_count, 1)
        self.assertIsNone(Machine.objects.get(pk=machine.pk).reserved_by)

    def test_extension_after_load_is_respected(self) -> None:
        stale = self._reserve("extended", self.now - datetime.timedelta(minutes=1))
        future = self.now + datetime.timedelta(days=3)
        Machine.objects.filter(pk=stale.pk).update(reserved_until=future)
        self.assertFalse(release_machine_if_expired(stale.pk))
        fresh = Machine.objects.get(pk=stale.pk)
        self.assertEqual(fresh.reserved_by, self.user)
        self.assertEqual(fresh.reserved_until, future)
        self.assertEqual(self._history(stale), 0)

    def test_not_released_when_not_eligible(self) -> None:
        past = self.now - datetime.timedelta(hours=1)
        permanent = self._reserve("perm", past, permanent=True)
        noend = self._reserve("noend", None)
        noone = self._reserve("noone", past, by=None)
        adm = self._reserve("adm", past)
        Machine.objects.filter(pk=adm.pk).update(administrative=True)
        admin_system = System.objects.create(name="AdminSystem2", administrative=True)
        adm_sys = self._reserve("admsys", past, system=admin_system)
        for machine in (permanent, noend, noone, adm, adm_sys):
            with self.subTest(machine=machine.fqdn):
                self.assertFalse(release_machine_if_expired(machine.pk))
                self.assertEqual(self._history(machine), 0)

    def test_missing_machine_returns_false(self) -> None:
        self.assertFalse(release_machine_if_expired(987654))

    def test_task_goes_through_helper(self) -> None:
        expired = self._reserve("viahelper", self.now - datetime.timedelta(minutes=1))
        target = "orthos2.taskmanager.tasks.reservations.release_machine_if_expired"
        with patch(target, return_value=True) as helper:
            result = ReleaseExpiredReservations().execute()
        helper.assert_called_once_with(expired.pk)
        self.assertEqual(result, {"released": [expired.fqdn]})
        with patch(target, return_value=False):
            self.assertEqual(ReleaseExpiredReservations().execute(), {"released": []})


class ExecuterReleaseSchedulingTest(TestCase):
    MODULE = "orthos2.taskmanager.executer"

    def _tasks(self) -> int:
        return SingleTask.objects.filter(name="ReleaseExpiredReservations").count()

    def test_executer_enqueues_every_interval(self) -> None:
        executer = TaskExecuter()
        interval = executer.reservation_release_interval
        self.assertEqual(interval, 300)

        with patch(f"{self.MODULE}.time.monotonic") as monotonic:
            monotonic.return_value = 1000.0
            self.assertTrue(executer.enqueue_release_if_due())
            self.assertEqual(self._tasks(), 1)
            SingleTask.objects.all().delete()

            monotonic.return_value = 1000.0 + interval - 1
            self.assertFalse(executer.enqueue_release_if_due())
            self.assertEqual(self._tasks(), 0)

            monotonic.return_value = 1000.0 + interval
            self.assertTrue(executer.enqueue_release_if_due())
            self.assertEqual(self._tasks(), 1)

    def test_executer_uses_configured_interval(self) -> None:
        ServerConfig.objects.create(
            key="tasks.reservations.release.interval.seconds", value="60"
        )
        executer = TaskExecuter()
        self.assertEqual(executer.reservation_release_interval, 60)

        with patch(f"{self.MODULE}.time.monotonic") as monotonic:
            monotonic.return_value = 1000.0
            self.assertTrue(executer.enqueue_release_if_due())
            monotonic.return_value = 1059.0
            self.assertFalse(executer.enqueue_release_if_due())
            monotonic.return_value = 1060.0
            self.assertTrue(executer.enqueue_release_if_due())

    def test_enqueue_does_not_run_release_inline(self) -> None:
        executer = TaskExecuter()
        with patch.object(ReleaseExpiredReservations, "execute") as execute:
            executer.enqueue_release_if_due()
        execute.assert_not_called()
