from hashlib import sha1

from django.test import TransactionTestCase
from django_test_migrations.migrator import Migrator

MODULE = "orthos2.taskmanager.tasks.daily"
ARGUMENTS = "[[], {}]"
EXPIRY = "DailyCheckReservationExpirations"
MACHINE_CHECKS = "DailyMachineChecks"


def _hash(name: str) -> str:
    return sha1("{}{}{}".format(name, MODULE, ARGUMENTS).encode("utf-8")).hexdigest()


class TestSeedDailyTasksMigration(TransactionTestCase):
    """
    Tests the data migration taskmanager 0003 that seeds the daily tasks.
    """

    def _migrate_to_old(self):
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(("taskmanager", "0002_taskresult"))
        return migrator, old_state

    def test_seed_migration_enables_expiry_task(self):
        migrator, old_state = self._migrate_to_old()
        old_state.apps.get_model("taskmanager", "DailyTask").objects.filter(
            name=EXPIRY
        ).delete()

        new_state = migrator.apply_tested_migration(
            ("taskmanager", "0003_seed_daily_tasks")
        )

        task = new_state.apps.get_model("taskmanager", "DailyTask").objects.get(
            hash=_hash(EXPIRY)
        )
        self.assertEqual(task.name, EXPIRY)
        self.assertEqual(task.module, MODULE)
        self.assertEqual(task.arguments, ARGUMENTS)
        self.assertEqual(task.priority, 10)
        self.assertTrue(task.enabled)
        migrator.reset()

    def test_seed_migration_adds_machine_checks_disabled(self):
        migrator, old_state = self._migrate_to_old()
        old_state.apps.get_model("taskmanager", "DailyTask").objects.filter(
            name=MACHINE_CHECKS
        ).delete()

        new_state = migrator.apply_tested_migration(
            ("taskmanager", "0003_seed_daily_tasks")
        )

        task = new_state.apps.get_model("taskmanager", "DailyTask").objects.get(
            hash=_hash(MACHINE_CHECKS)
        )
        self.assertEqual(task.name, MACHINE_CHECKS)
        self.assertEqual(task.module, MODULE)
        self.assertEqual(task.arguments, ARGUMENTS)
        self.assertEqual(task.priority, 10)
        self.assertFalse(task.enabled)
        migrator.reset()

    def test_seed_migration_keeps_existing_rows(self):
        migrator, old_state = self._migrate_to_old()
        DailyTask = old_state.apps.get_model("taskmanager", "DailyTask")
        DailyTask.objects.filter(name__in=[EXPIRY, MACHINE_CHECKS]).delete()
        DailyTask.objects.create(
            name=EXPIRY,
            module=MODULE,
            arguments=ARGUMENTS,
            hash=_hash(EXPIRY),
            enabled=False,
            priority=10,
        )
        DailyTask.objects.create(
            name=MACHINE_CHECKS,
            module=MODULE,
            arguments=ARGUMENTS,
            hash=_hash(MACHINE_CHECKS),
            enabled=True,
            priority=10,
        )

        new_state = migrator.apply_tested_migration(
            ("taskmanager", "0003_seed_daily_tasks")
        )

        NewDailyTask = new_state.apps.get_model("taskmanager", "DailyTask")
        self.assertEqual(NewDailyTask.objects.filter(name=EXPIRY).count(), 1)
        self.assertEqual(NewDailyTask.objects.filter(name=MACHINE_CHECKS).count(), 1)
        self.assertFalse(NewDailyTask.objects.get(name=EXPIRY).enabled)
        self.assertTrue(NewDailyTask.objects.get(name=MACHINE_CHECKS).enabled)
        migrator.reset()

    def test_seed_migration_reverse_removes_seeded_rows(self):
        migrator, old_state = self._migrate_to_old()
        DailyTask = old_state.apps.get_model("taskmanager", "DailyTask")
        DailyTask.objects.filter(name__in=[EXPIRY, MACHINE_CHECKS]).delete()
        new_state = migrator.apply_tested_migration(
            ("taskmanager", "0003_seed_daily_tasks")
        )
        NewDailyTask = new_state.apps.get_model("taskmanager", "DailyTask")
        self.assertEqual(
            NewDailyTask.objects.filter(name__in=[EXPIRY, MACHINE_CHECKS]).count(), 2
        )
        other = NewDailyTask.objects.create(
            name="DailyOther",
            module=MODULE,
            arguments=ARGUMENTS,
            hash=_hash("DailyOther"),
            enabled=True,
            priority=10,
        )

        reverted_state = migrator.apply_tested_migration(
            ("taskmanager", "0002_taskresult")
        )

        RevertedDailyTask = reverted_state.apps.get_model("taskmanager", "DailyTask")
        self.assertFalse(
            RevertedDailyTask.objects.filter(name__in=[EXPIRY, MACHINE_CHECKS]).exists()
        )
        self.assertTrue(RevertedDailyTask.objects.filter(pk=other.pk).exists())
        migrator.reset()
