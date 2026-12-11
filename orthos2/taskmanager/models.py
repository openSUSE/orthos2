import json
import logging
import uuid
from datetime import datetime, timedelta
from hashlib import sha1
from typing import Any, Optional

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from . import Priority

logger = logging.getLogger("tasks")


class TaskResult(models.Model):
    """
    Outcome of a task that was submitted via `TaskManager.submit()`.

    The TaskManager runs as a separate process, so results cannot be kept in memory. The primary
    key is the task ID that is handed to consumers (UI/API) for polling.
    """

    class State:
        QUEUED = "queued"
        RUNNING = "running"
        SUCCEEDED = "succeeded"
        FAILED = "failed"

        CHOICES = (
            (QUEUED, "queued"),
            (RUNNING, "running"),
            (SUCCEEDED, "succeeded"),
            (FAILED, "failed"),
        )
        FINAL = (SUCCEEDED, FAILED)

    MAX_RESULT_BYTES = 16 * 1024
    MAX_ERROR_CHARS = 2048
    RETENTION_KEY = "tasks.results.retention.hours"
    RETENTION_FALLBACK = "24"

    class Meta:  # type: ignore
        verbose_name = "Task Result"
        ordering = ["-created"]

    id: "models.UUIDField[uuid.UUID, uuid.UUID]" = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )

    task_name: "models.CharField[str, str]" = models.CharField(max_length=200)

    state: "models.CharField[str, str]" = models.CharField(
        max_length=16,
        choices=State.CHOICES,
        default=State.QUEUED,
        db_index=True,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    result = models.JSONField(null=True, blank=True)

    error: "models.TextField[str, str]" = models.TextField(blank=True, default="")

    created: "models.DateTimeField[datetime, datetime]" = models.DateTimeField(
        auto_now_add=True, db_index=True
    )

    started: "models.DateTimeField[Optional[datetime], Optional[datetime]]" = (
        models.DateTimeField(null=True, blank=True)
    )

    finished: "models.DateTimeField[Optional[datetime], Optional[datetime]]" = (
        models.DateTimeField(null=True, blank=True)
    )

    @property
    def is_final(self) -> bool:
        return self.state in self.State.FINAL

    @property
    def duration(self) -> Optional[timedelta]:
        if self.started and self.finished:
            return self.finished - self.started
        return None

    @classmethod
    def mark_running(cls, pk: Any) -> None:
        # Update by filter, so that a result deleted in the meantime is tolerated.
        cls.objects.filter(pk=pk).update(
            state=cls.State.RUNNING, started=timezone.now()
        )

    @classmethod
    def mark_succeeded(cls, pk: Any, value: Any) -> None:
        error = ""
        stored: Any = None
        if value is not None:
            try:
                serialized = json.dumps(value)
            except (TypeError, ValueError):
                error = "Result discarded: not JSON serializable."
            else:
                if len(serialized.encode("utf-8")) > cls.MAX_RESULT_BYTES:
                    error = "Result discarded: too large to store."
                else:
                    stored = value
        cls.objects.filter(pk=pk).update(
            state=cls.State.SUCCEEDED,
            result=stored,
            error=error,
            finished=timezone.now(),
        )

    @classmethod
    def mark_failed(cls, pk: Any, message: str) -> None:
        cls.objects.filter(pk=pk).update(
            state=cls.State.FAILED,
            error=message[: cls.MAX_ERROR_CHARS],
            finished=timezone.now(),
        )

    @classmethod
    def prune(cls) -> int:
        """Delete results older than the configured retention. Returns the number deleted."""
        from orthos2.data.models import ServerConfig

        raw = ServerConfig.get_server_config_manager().by_key(  # type: ignore
            cls.RETENTION_KEY, fallback=cls.RETENTION_FALLBACK
        )
        try:
            hours = int(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            logger.warning("Invalid %s value %r, using default", cls.RETENTION_KEY, raw)
            hours = int(cls.RETENTION_FALLBACK)
        cutoff = timezone.now() - timedelta(hours=hours)
        deleted, _ = cls.objects.filter(created__lt=cutoff).delete()
        return deleted

    def __str__(self) -> str:
        return "{} ({})".format(self.task_name, self.id)


class BaseTask(models.Model):
    class Type:
        SINGLE = 0
        DAILY = 1

    class Meta:  # type: ignore
        # pyright disable in inherited Tasks due to https://github.com/microsoft/pylance-release/issues/3814
        abstract = True

    name: "models.CharField[str, str]" = models.CharField(max_length=200, blank=False)

    module: "models.CharField[str, str]" = models.CharField(max_length=200, blank=False)

    arguments: "models.TextField[str, str]" = models.TextField(default="[[], {}]")

    hash: "models.CharField[str, str]" = models.CharField(max_length=40, unique=True)

    priority: "models.SmallIntegerField[int, int]" = models.SmallIntegerField(
        choices=Priority.CHOICES,
        default=Priority.NORMAL,
        blank=False,
    )

    running: "models.BooleanField[bool, bool]" = models.BooleanField(
        null=False,
        default=False,
    )

    updated: "models.DateTimeField[datetime, datetime]" = models.DateTimeField(
        "Updated at",
        auto_now=True,
    )

    created: "models.DateTimeField[datetime, datetime]" = models.DateTimeField(
        "Created at",
        auto_now_add=True,
    )

    def generate_hash(self) -> str:
        """Generate hash from name, module and arguments."""
        hash = sha1(
            "{}{}{}".format(self.name, self.module, self.arguments).encode("utf-8")
        ).hexdigest()

        return hash

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Save task in database and sets hash before."""
        self.hash = self.generate_hash()
        super(BaseTask, self).save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class DailyTask(BaseTask):
    class Meta:  # type: ignore
        verbose_name = "Daily Task"

    executed_at: "models.DateTimeField[datetime, datetime]" = models.DateTimeField(
        default=timezone.now,
        editable=False,
    )

    enabled: "models.BooleanField[bool, bool]" = models.BooleanField(default=True)

    type = BaseTask.Type.DAILY


class SingleTask(BaseTask):
    class Meta:  # type: ignore
        verbose_name = "Single Task"

    type = BaseTask.Type.SINGLE

    result = models.OneToOneField(
        TaskResult,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.SET_NULL,
        related_name="singletask",
    )


class Task:
    def __new__(cls, *args: Any, **kwargs: Any) -> "Task":
        """Store arguments in attribute for database store."""
        instance = super(Task, cls).__new__(cls)
        instance.__arguments = (args, kwargs)  # type: ignore
        instance.basetask_type = None  # type: ignore
        instance.result_id = None  # type: ignore
        return instance

    def execute(self) -> Any:
        """
        Execute the task.

        Subclasses override this. A task may return a small JSON-serializable value, which is
        stored in its `TaskResult` if the task was submitted via `TaskManager.submit()`.
        """

    def _run_and_record(self) -> None:
        """
        Run `execute()` of the subclass and record the outcome in the linked `TaskResult`.

        This wrapper is intended to catch unpredictable exceptions in order to log them in the
        log file (otherwise, exceptions only occurs in terminal).
        """
        result_id = getattr(self, "result_id", None)
        if result_id is not None:
            TaskResult.mark_running(result_id)
        try:
            value = self.execute()
        except Exception as e:
            logger.exception(e)
            if result_id is not None:
                TaskResult.mark_failed(result_id, str(e) or e.__class__.__name__)
        else:
            if result_id is not None:
                TaskResult.mark_succeeded(result_id, value)


class TaskManager:
    @staticmethod
    def add(task: Task) -> None:
        """Add tasks to database for execution."""
        try:
            arguments = json.dumps(task._Task__arguments)  # type: ignore
        except TypeError:
            logger.exception(
                "%s: arguments are not JSON serializable", task.__class__.__name__
            )
            return

        SingleTask.objects.get_or_create(
            name=task.__class__.__name__,
            module=task.__class__.__module__,
            arguments=arguments,
        )

    @staticmethod
    def submit(task: Task, user: Any = None) -> TaskResult:
        """
        Add a task to the database for execution and track its outcome.

        Identical pending tasks are merged (as in `add()`) and share one result, so the same task ID
        is returned for them.
        """
        arguments = json.dumps(task._Task__arguments)  # type: ignore

        with transaction.atomic():
            singletask, _ = SingleTask.objects.select_for_update().get_or_create(
                name=task.__class__.__name__,
                module=task.__class__.__module__,
                arguments=arguments,
            )
            if singletask.result_id is not None:
                return singletask.result  # type: ignore
            result = TaskResult.objects.create(
                task_name=task.__class__.__name__, user=user
            )
            singletask.result = result
            singletask.save()
            return result
