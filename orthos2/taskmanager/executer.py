import importlib
import json
import logging
import time
from queue import Empty as queueEmpty
from queue import Queue
from threading import Thread
from typing import TYPE_CHECKING, Dict, Optional, Tuple

from django import db
from django.db.utils import InterfaceError
from django.utils import timezone

from orthos2.data.models import ServerConfig
from orthos2.taskmanager import Priority
from orthos2.taskmanager.models import (
    BaseTask,
    DailyTask,
    SingleTask,
    TaskManager,
    TaskResult,
)
from orthos2.taskmanager.tasks.reservations import ReleaseExpiredReservations

if TYPE_CHECKING:
    from .models import Task

logger = logging.getLogger("tasks")

PRIORITIES = [Priority.HIGH, Priority.NORMAL]


class TaskExecuter(Thread):
    """TaskExecuter pulls tasks from the database and executes them asynchrously."""

    def __init__(self) -> None:
        Thread.__init__(self)
        self._stop_execution = False
        self._last_release_enqueue: Optional[float] = None
        self.reservation_release_interval = (
            ServerConfig.get_server_config_manager().get_reservation_release_interval()
        )
        self.daily_check_run = timezone.localtime()

        self.queue: Dict[int, Queue[BaseTask]] = {
            Priority.HIGH: Queue(),
            Priority.NORMAL: Queue(),
        }
        self.concurrency = int(
            ServerConfig.get_server_config_manager().by_key(  # type: ignore
                "tasks.concurrency.max",
                fallback="4",
            )
        )

    def get_daily_tasks(self) -> None:
        """Check for daily tasks and store them in the queue for processing."""
        now = timezone.localtime()
        today = timezone.localdate()

        dailytasks = DailyTask.objects.filter(enabled=True).order_by("priority")
        daily_execution_time = (
            ServerConfig.get_server_config_manager().get_daily_execution_time()
        )
        if daily_execution_time is None:
            logger.error("Daily Task execution time not set!")
            return
        for dailytask in dailytasks:
            if timezone.localdate(dailytask.executed_at) < today:
                if now.time() > daily_execution_time:
                    dailytask.executed_at = timezone.localtime()
                    dailytask.running = True
                    dailytask.save()
                    self.queue[dailytask.priority].put(dailytask)

    def enqueue_release_if_due(self) -> bool:
        """
        Enqueue the release of expired reservations if the interval has elapsed.

        Only the enqueueing happens here, the release itself runs in a task thread.
        """
        now = time.monotonic()
        last = self._last_release_enqueue
        if last is not None and now - last < self.reservation_release_interval:
            return False
        self._last_release_enqueue = now
        TaskManager.add(ReleaseExpiredReservations())
        return True

    def get_single_tasks(self) -> None:
        """Get all single tasks from database and store them in the queue for processing."""
        singletasks = SingleTask.objects.filter(running=False).order_by("priority")
        for singletask in singletasks:
            singletask.running = True
            singletask.save()
            self.queue[singletask.priority].put(singletask)

    def reset_stale_running_tasks(self) -> None:
        """
        Clear the 'running' flag left behind on tasks that were mid-execution.

        The flag is left behind when the taskmanager process last stopped (crash, restart, kill -9).
        This process just started and tracks no threads yet, so any task
        still marked running in the database is necessarily stale, not
        actually in progress.
        """
        stale_daily = DailyTask.objects.filter(running=True)
        stale_daily_count = stale_daily.count()
        if stale_daily_count:
            logger.warning(
                "Resetting %d daily task(s) stuck as running from a previous "
                "taskmanager run.",
                stale_daily_count,
            )
            stale_daily.update(running=False)

        # Tracked tasks are not re-run: an interrupted action (e.g. a power cycle) must never be
        # replayed unattended. Their result is failed and the task dropped instead.
        interrupted = SingleTask.objects.filter(running=True, result__isnull=False)
        for singletask in interrupted:
            logger.warning(
                "Failing tracked task %s interrupted by a taskmanager restart.",
                singletask.name,
            )
            TaskResult.mark_failed(
                singletask.result_id,
                "Task was interrupted by a task manager restart.",
            )
            singletask.delete()

        stale_single = SingleTask.objects.filter(running=True)
        stale_single_count = stale_single.count()
        if stale_single_count:
            logger.warning(
                "Resetting %d single task(s) stuck as running from a previous "
                "taskmanager run.",
                stale_single_count,
            )
            stale_single.update(running=False)

    def reset_daily_task(self, hash: str) -> None:
        """Reset daily task and unset 'running' field."""
        try:
            dailytask = DailyTask.objects.get(hash=hash)
            dailytask.running = False
            dailytask.save()
        except DailyTask.DoesNotExist:
            logger.exception("Daily task not found")

    def remove_single_task(self, hash: str, failure: Optional[str] = None) -> None:
        """Remove task from database, optionally failing its tracked result."""
        try:
            singletask = SingleTask.objects.get(hash=hash)
        except SingleTask.DoesNotExist:
            logger.exception("Single task not found")
            return
        if failure and singletask.result_id is not None:
            TaskResult.mark_failed(singletask.result_id, failure)
        singletask.delete()

    def _check_threads(self, running_threads: Dict[str, Tuple[Thread, "Task"]]) -> None:
        for hash, values in list(running_threads.items()):
            thread = values[0]
            task = values[1]
            # check if thread has finished...
            if not thread.is_alive():
                if task.basetask_type == BaseTask.Type.SINGLE:  # type: ignore
                    self.remove_single_task(hash)
                else:
                    self.reset_daily_task(hash)
                del running_threads[hash]
                logger.debug("Thread [%s] %s exited", hash[:8], task.__class__.__name__)

    def run(self) -> None:
        """Main thread function."""
        self.reset_stale_running_tasks()
        running_threads: Dict[str, Tuple[Thread, "Task"]] = {}
        while not self._stop_execution:
            queue = None
            if len(running_threads) >= self.concurrency:
                time.sleep(0.25)
                self._check_threads(running_threads)
                continue
            try:
                self.enqueue_release_if_due()
                self.get_single_tasks()
                self.get_daily_tasks()

                try:
                    basetask = self.queue[Priority.HIGH].get(timeout=1)
                    queue = self.queue[Priority.HIGH]
                except queueEmpty:
                    try:
                        basetask = self.queue[Priority.NORMAL].get(timeout=1)
                        queue = self.queue[Priority.NORMAL]
                    except queueEmpty:
                        continue

                try:
                    module = importlib.import_module(basetask.module)
                    TaskClass = getattr(module, basetask.name)

                    args = json.loads(basetask.arguments)[0]
                    kwargs = json.loads(basetask.arguments)[1]
                except ImportError:
                    logger.exception("Can't import task module '%s'", basetask.module)
                    self.remove_single_task(
                        basetask.hash, failure="Task module could not be imported."
                    )
                    continue
                except AttributeError:
                    logger.exception("Unknown task class '%s'", basetask.name)
                    self.remove_single_task(
                        basetask.hash, failure="Unknown task class."
                    )
                    continue
                except ValueError:
                    logger.exception("Invalid JSON arguments: %s", basetask.arguments)
                    continue

                if basetask.hash not in running_threads:
                    task = TaskClass(*args, **kwargs)
                    task.result_id = getattr(basetask, "result_id", None)

                    if isinstance(basetask, SingleTask):
                        task.basetask_type = BaseTask.Type.SINGLE
                    else:
                        task.basetask_type = BaseTask.Type.DAILY

                    # the wrapper catches and logs exceptions and records the result
                    thread = Thread(target=task._run_and_record)
                    thread.start()

                    running_threads[basetask.hash] = (thread, task)
                    logger.debug(
                        "Thread [%s] %s:%s started...",
                        basetask.hash[:8],
                        basetask.name,
                        basetask.arguments,
                    )
            except InterfaceError:
                # InterfaceError is raised when the connection is closed from the db side.
                # Closing it in django forces the creation of a new connection for the next access.
                db.connection.close()
            except Exception as e:
                logger.exception(e)
            finally:
                if queue:
                    queue.task_done()
                self._check_threads(running_threads)

    def finish(self) -> None:
        self._stop_execution = True
