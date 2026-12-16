****************************************
Daily Tasks
****************************************

.. note:: This page is only visible to you if you have administrator rights.

Daily Tasks are recurring background jobs processed by the Orthos 2 Taskmanager on a schedule. This page lists and
manages them.

.. image:: ../img/userguide/37_daily_tasks.png
  :alt: Orthos2 Daily Tasks List

- Name: The task's name.
- Module: The Python module implementing the task.
- Enabled: Whether the task is currently scheduled to run.
- Running: Whether the task is currently executing.

You can force a task to run on its next poll, enable/disable it, or clear a stuck "Running" flag from this page.

Seeded Daily Tasks
==================

Two daily tasks are created automatically when Orthos 2 is installed or upgraded. Existing entries are never
overwritten, so your changes to them are kept.

``DailyCheckReservationExpirations`` (enabled)
  Checks every reserved, non-administrative machine with a limited reservation. It sends the expiration reminder
  emails (five, two and one day before the end and on the day of expiration) and releases reservations that have ended.

``DailyMachineChecks`` (disabled)
  Triggers a full check and scan of all machines. This is disabled by default because it scans every machine. Enable it
  on the page above if you want it.

Release of Expired Reservations
===============================

Independent of the daily tasks, the Taskmanager checks for expired reservations every five minutes (configurable with
``tasks.reservations.release.interval.seconds``) and releases them.
A reservation is therefore released within about five minutes of its end time, which matters for reservations that last
only a few hours. Permanent reservations and administrative machines are never released automatically. This check is
always active and is not listed on the Daily Tasks page.

.. warning::

   On the first start after an upgrade, reservations that already expired are released as well, which reinstalls
   machines with autoreinstall and deletes VMs with automatic deletion. See :ref:`reservation-expiry` in the
   administrator guide before upgrading.
