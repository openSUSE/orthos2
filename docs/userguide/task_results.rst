****************************************
Task Results
****************************************

.. note:: This page is only visible to you if you have administrator rights.

Some background jobs, for example power actions on a machine, report their outcome back to the user that started
them. The outcome of such a job is stored as a *Task Result*, identified by its task ID. This page lists all stored
results.

- ID: The (shortened) task ID. Click it to see the full result and error text.
- Task: The task's name.
- State: ``queued``, ``running``, ``succeeded`` or ``failed``.
- User: The user that started the task.

The list can be filtered by state and task name. A result can be deleted manually. Results are also deleted
automatically after the retention time set in ``tasks.results.retention.hours`` (default 24 hours) by the daily task
``DailyTaskResultCleanup``.

If the Taskmanager is restarted while such a task runs, the task is not run again. Its result is set to ``failed``
instead.
