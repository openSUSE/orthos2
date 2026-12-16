"""Tests for the daily tasks fixture."""

import importlib

from django.core.management import call_command
from django.test import TestCase

from orthos2.taskmanager.models import DailyTask, Task

FIXTURE = "orthos2/taskmanager/fixtures/dailytasks.json"
SEEDED_BY_MIGRATION = {"DailyMachineChecks", "DailyCheckReservationExpirations"}


class DailyTasksFixtureTest(TestCase):
    def test_fixture_loads_on_top_of_the_seeded_tasks(self) -> None:
        """The migration seeds some daily tasks, loading the fixture must neither clash nor duplicate them."""
        seeded = {
            name: DailyTask.objects.get(name=name).enabled
            for name in SEEDED_BY_MIGRATION
        }

        call_command("loaddata", FIXTURE, verbosity=0)

        for name, enabled in seeded.items():
            self.assertEqual(DailyTask.objects.filter(name=name).count(), 1)
            self.assertEqual(DailyTask.objects.get(name=name).enabled, enabled)

    def test_every_task_in_the_fixture_is_importable(self) -> None:
        call_command("loaddata", FIXTURE, verbosity=0)

        for dailytask in DailyTask.objects.all():
            module = importlib.import_module(dailytask.module)
            self.assertTrue(issubclass(getattr(module, dailytask.name), Task))
            self.assertEqual(dailytask.hash, dailytask.generate_hash())
