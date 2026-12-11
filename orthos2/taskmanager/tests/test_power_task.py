"""Tests for the MachinePowercycle task, Machine.queue_powercycle() and result messages."""

from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from orthos2.data.models import Architecture, Machine, System
from orthos2.taskmanager.models import SingleTask, TaskResult
from orthos2.taskmanager.tasks import registry
from orthos2.taskmanager.tasks.power import MachinePowercycle, describe_power_result


class _PowerBase(TestCase):
    fixtures = ["orthos2/data/fixtures/tests/test_domain_orthos2test.json"]

    def setUp(self) -> None:
        self.machine = Machine.objects.create(
            fqdn="testmachine.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
        )
        User = get_user_model()
        self.user = User.objects.create_user("alice", password="x")
        self.superuser = User.objects.create_superuser("root", "r@x.test", "x")
        patcher = patch.object(Machine, "has_remotepower", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class MachinePowercycleTaskTest(_PowerBase):
    def test_is_registered_as_single_task(self) -> None:
        assert MachinePowercycle in registry.SINGLE_TASK_CLASSES

    @patch.object(Machine, "powercycle")
    def test_status_returns_status_and_device(self, powercycle: MagicMock) -> None:
        powercycle.return_value = "on"
        with patch.object(Machine, "remotepower", create=True) as rp:
            rp.name = "bmc1"
            value = MachinePowercycle(self.machine.pk, "status", None).execute()

        powercycle.assert_called_once_with("status")
        assert value == {"action": "status", "status": "on", "device": "bmc1"}

    @patch.object(Machine, "powercycle")
    def test_action_returns_success(self, powercycle: MagicMock) -> None:
        powercycle.return_value = True

        value = MachinePowercycle(self.machine.pk, "reboot", None).execute()

        powercycle.assert_called_once_with("reboot")
        assert value == {"action": "reboot", "success": True}

    @patch.object(Machine, "reboot")
    def test_permission_is_rechecked_when_the_task_runs(
        self, reboot: MagicMock
    ) -> None:
        # Allowed when queued, but the reservation is gone by the time the task runs.
        self.machine.reserved_by = self.user
        self.machine.save()
        self.machine.queue_powercycle("reboot", user=self.user)
        self.machine.reserved_by = None
        self.machine.save()

        with self.assertRaises(PermissionDenied):
            MachinePowercycle(self.machine.pk, "reboot", self.user.pk).execute()

        reboot.assert_not_called()

    @patch.object(Machine, "powercycle")
    def test_still_permitted_user_can_run(self, powercycle: MagicMock) -> None:
        powercycle.return_value = True

        MachinePowercycle(self.machine.pk, "reboot", self.superuser.pk).execute()

        powercycle.assert_called_once_with("reboot", user=self.superuser)

    @patch.object(Machine, "reboot")
    def test_deleted_user_does_not_fall_back_to_unchecked_run(
        self, reboot: MagicMock
    ) -> None:
        user_id = self.user.pk
        self.user.delete()

        with self.assertRaises(PermissionDenied):
            MachinePowercycle(self.machine.pk, "reboot", user_id).execute()

        reboot.assert_not_called()

    @patch.object(Machine, "powercycle", side_effect=Exception("BMC unreachable"))
    def test_failure_is_recorded_by_wrapper(self, _: MagicMock) -> None:
        result = TaskResult.objects.create(task_name="MachinePowercycle")
        task = MachinePowercycle(self.machine.pk, "on", None)
        task.result_id = result.pk  # type: ignore[attr-defined]

        task._run_and_record()

        result.refresh_from_db()
        assert result.state == TaskResult.State.FAILED
        assert "BMC unreachable" in result.error


class QueuePowercycleTest(_PowerBase):
    def test_queues_tracked_task_for_user(self) -> None:
        self.machine.reserved_by = self.user
        self.machine.save()

        result = self.machine.queue_powercycle("reboot", user=self.user)

        assert result.user == self.user
        assert result.task_name == "MachinePowercycle"
        singletask = SingleTask.objects.get()
        assert singletask.result_id == result.pk
        assert singletask.name == "MachinePowercycle"

    def test_unknown_action_raises_immediately(self) -> None:
        with self.assertRaises(Exception):
            self.machine.queue_powercycle("explode", user=self.superuser)
        assert not SingleTask.objects.exists()

    def test_missing_remotepower_raises_immediately(self) -> None:
        with patch.object(Machine, "has_remotepower", return_value=False):
            with self.assertRaises(Exception):
                self.machine.queue_powercycle("on", user=self.superuser)
        assert not SingleTask.objects.exists()

    def test_permission_is_checked_at_submit_time(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.machine.queue_powercycle("on", user=self.user)
        assert not SingleTask.objects.exists()

    def test_different_users_do_not_share_a_task(self) -> None:
        first = self.machine.queue_powercycle("status", user=self.superuser)
        other = get_user_model().objects.create_superuser("root2", "r2@x.test", "x")
        second = self.machine.queue_powercycle("status", user=other)

        assert first.pk != second.pk

    def test_double_submit_by_same_user_shares_task_id(self) -> None:
        first = self.machine.queue_powercycle("status", user=self.superuser)
        second = self.machine.queue_powercycle("status", user=self.superuser)

        assert first.pk == second.pk


class DescribePowerResultTest(TestCase):
    def _result(self, state: str, **kwargs: Any) -> TaskResult:
        return TaskResult(task_name="MachinePowercycle", state=state, **kwargs)

    def test_pending_is_not_done(self) -> None:
        for state in (TaskResult.State.QUEUED, TaskResult.State.RUNNING):
            done, cls, message = describe_power_result(self._result(state))
            assert not done
            assert cls == "info"
            assert message

    def test_status_success(self) -> None:
        result = self._result(
            TaskResult.State.SUCCEEDED,
            result={"action": "status", "status": "on", "device": "bmc1"},
        )

        assert describe_power_result(result) == (True, "info", "Status: On")
        assert describe_power_result(result, with_device=True)[2] == "Status: On (bmc1)"

    def test_action_success(self) -> None:
        result = self._result(
            TaskResult.State.SUCCEEDED, result={"action": "on", "success": True}
        )

        assert describe_power_result(result) == (
            True,
            "success",
            "Machine successfully power cycled!",
        )

    def test_action_reported_unsuccessful(self) -> None:
        result = self._result(
            TaskResult.State.SUCCEEDED, result={"action": "on", "success": False}
        )

        assert describe_power_result(result) == (True, "danger", "Power cycle failed!")

    def test_failed_includes_error(self) -> None:
        result = self._result(TaskResult.State.FAILED, error="BMC unreachable")

        done, cls, message = describe_power_result(result)

        assert done
        assert cls == "danger"
        assert "BMC unreachable" in message

    def test_failed_without_error(self) -> None:
        done, cls, message = describe_power_result(
            self._result(TaskResult.State.FAILED)
        )

        assert (done, cls) == (True, "danger")
        assert message
