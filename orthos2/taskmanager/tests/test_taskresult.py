"""Tests for TaskResult, TaskManager.submit() and the result recording of tasks."""

from datetime import timedelta
from hashlib import sha1
from typing import Any, Optional

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from orthos2.data.models import ServerConfig
from orthos2.taskmanager import Priority
from orthos2.taskmanager.executer import TaskExecuter
from orthos2.taskmanager.models import (
    DailyTask,
    SingleTask,
    Task,
    TaskManager,
    TaskResult,
)
from orthos2.taskmanager.tasks import registry
from orthos2.taskmanager.tasks.daily import DailyTaskResultCleanup


class _Echo(Task):
    """Task returning a value, used to exercise result recording."""

    def __init__(self, value: Any = None) -> None:
        self.value = value

    def execute(self) -> Any:
        return self.value


class _Boom(Task):
    def __init__(self, message: str = "boom") -> None:
        self.message = message

    def execute(self) -> None:
        raise RuntimeError(self.message)


def _run(task: Task, result: Optional[TaskResult]) -> None:
    task.result_id = result.pk if result else None  # type: ignore[attr-defined]
    task._run_and_record()  # type: ignore[attr-defined]


class SubmitTest(TestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user("alice", password="x")
        self.other = get_user_model().objects.create_user("bob", password="x")

    def test_submit_creates_queued_result_linked_to_singletask(self) -> None:
        result = TaskManager.submit(_Echo(1), user=self.user)

        assert result.state == TaskResult.State.QUEUED
        assert result.user == self.user
        assert result.task_name == "_Echo"
        singletask = SingleTask.objects.get()
        assert singletask.result_id == result.pk

    def test_submit_identical_pending_task_returns_same_result(self) -> None:
        first = TaskManager.submit(_Echo(1), user=self.user)
        second = TaskManager.submit(_Echo(1), user=self.user)

        assert first.pk == second.pk
        assert SingleTask.objects.count() == 1
        assert TaskResult.objects.count() == 1

    def test_submit_different_arguments_create_separate_results(self) -> None:
        first = TaskManager.submit(_Echo(1), user=self.user)
        second = TaskManager.submit(_Echo(2), user=self.user)

        assert first.pk != second.pk

    def test_add_stays_untracked(self) -> None:
        TaskManager.add(_Echo(1))

        assert SingleTask.objects.get().result_id is None
        assert TaskResult.objects.count() == 0

    def test_submit_attaches_result_to_existing_untracked_task(self) -> None:
        TaskManager.add(_Echo(1))

        result = TaskManager.submit(_Echo(1), user=self.user)

        assert SingleTask.objects.get().result_id == result.pk

    def test_submit_without_user(self) -> None:
        result = TaskManager.submit(_Echo(1))

        assert result.user is None


class RunAndRecordTest(TestCase):
    def test_success_stores_json_result(self) -> None:
        result = TaskResult.objects.create(task_name="_Echo")

        _run(_Echo({"a": 1}), result)

        result.refresh_from_db()
        assert result.state == TaskResult.State.SUCCEEDED
        assert result.result == {"a": 1}
        assert result.error == ""
        assert result.started is not None
        assert result.finished is not None

    def test_failure_stores_error_and_does_not_raise(self) -> None:
        result = TaskResult.objects.create(task_name="_Boom")

        _run(_Boom("kaputt"), result)

        result.refresh_from_db()
        assert result.state == TaskResult.State.FAILED
        assert "kaputt" in result.error
        assert result.result is None
        assert result.finished is not None

    def test_error_is_truncated(self) -> None:
        result = TaskResult.objects.create(task_name="_Boom")

        _run(_Boom("x" * 10000), result)

        result.refresh_from_db()
        assert len(result.error) <= TaskResult.MAX_ERROR_CHARS

    def test_oversized_result_is_dropped(self) -> None:
        result = TaskResult.objects.create(task_name="_Echo")

        _run(_Echo("x" * (TaskResult.MAX_RESULT_BYTES + 1)), result)

        result.refresh_from_db()
        assert result.state == TaskResult.State.SUCCEEDED
        assert result.result is None
        assert "too large" in result.error

    def test_unserializable_result_is_dropped(self) -> None:
        result = TaskResult.objects.create(task_name="_Echo")

        _run(_Echo(object()), result)

        result.refresh_from_db()
        assert result.state == TaskResult.State.SUCCEEDED
        assert result.result is None
        assert result.error

    def test_untracked_task_runs_unchanged(self) -> None:
        _run(_Echo(1), None)
        _run(_Boom(), None)

        assert TaskResult.objects.count() == 0

    def test_result_deleted_while_running_does_not_crash(self) -> None:
        class _DeletesResult(Task):
            def __init__(self, pk: Any) -> None:
                self.pk = pk

            def execute(self) -> Any:
                TaskResult.objects.filter(pk=self.pk).delete()
                return 1

        result = TaskResult.objects.create(task_name="x")

        _run(_DeletesResult(result.pk), result)

        assert TaskResult.objects.count() == 0


class ExecuterIntegrationTest(TestCase):
    def test_reset_stale_fails_tracked_result_and_drops_task(self) -> None:
        result = TaskResult.objects.create(
            task_name="_Echo", state=TaskResult.State.RUNNING
        )
        SingleTask.objects.create(name="_Echo", module="x", running=True, result=result)

        TaskExecuter().reset_stale_running_tasks()

        result.refresh_from_db()
        assert result.state == TaskResult.State.FAILED
        assert "restart" in result.error
        assert not SingleTask.objects.exists()

    def test_reset_stale_still_requeues_untracked_task(self) -> None:
        task = SingleTask.objects.create(name="_Echo", module="x", running=True)

        TaskExecuter().reset_stale_running_tasks()

        task.refresh_from_db()
        assert not task.running

    def test_reset_stale_leaves_queued_tracked_task_alone(self) -> None:
        result = TaskResult.objects.create(task_name="_Echo")
        task = SingleTask.objects.create(
            name="_Echo", module="x", running=False, result=result
        )

        TaskExecuter().reset_stale_running_tasks()

        task.refresh_from_db()
        result.refresh_from_db()
        assert result.state == TaskResult.State.QUEUED


class PruneTest(TestCase):
    def _old(self, hours: int, state: str = TaskResult.State.SUCCEEDED) -> TaskResult:
        result = TaskResult.objects.create(task_name="x", state=state)
        TaskResult.objects.filter(pk=result.pk).update(
            created=timezone.now() - timedelta(hours=hours)
        )
        return result

    def test_prune_deletes_rows_older_than_default_retention(self) -> None:
        old = self._old(25)
        fresh = self._old(1)

        deleted = TaskResult.prune()

        assert deleted == 1
        assert not TaskResult.objects.filter(pk=old.pk).exists()
        assert TaskResult.objects.filter(pk=fresh.pk).exists()

    def test_prune_removes_abandoned_unfinished_rows_too(self) -> None:
        old = self._old(30, state=TaskResult.State.RUNNING)

        TaskResult.prune()

        assert not TaskResult.objects.filter(pk=old.pk).exists()

    def test_prune_honours_server_config(self) -> None:
        manager = ServerConfig.get_server_config_manager()
        manager.by_key("tasks.results.retention.hours", fallback="24")
        ServerConfig.objects.filter(key="tasks.results.retention.hours").update(
            value="2"
        )
        old = self._old(3)
        fresh = self._old(1)

        TaskResult.prune()

        assert not TaskResult.objects.filter(pk=old.pk).exists()
        assert TaskResult.objects.filter(pk=fresh.pk).exists()

    def test_cleanup_task_prunes(self) -> None:
        old = self._old(48)

        DailyTaskResultCleanup().execute()

        assert not TaskResult.objects.filter(pk=old.pk).exists()

    def test_cleanup_task_is_registered(self) -> None:
        assert DailyTaskResultCleanup in registry.DAILY_TASK_CLASSES


class MigrationRowTest(TestCase):
    def test_migration_created_enabled_daily_task(self) -> None:
        row = DailyTask.objects.get(name="DailyTaskResultCleanup")

        assert row.enabled
        assert row.module == "orthos2.taskmanager.tasks.daily"
        assert row.arguments == "[[], {}]"
        assert row.priority == Priority.NORMAL
        assert row.hash == row.generate_hash()
        assert (
            row.hash
            == sha1(f"{row.name}{row.module}{row.arguments}".encode()).hexdigest()
        )
