from hashlib import sha1

from django.db import migrations

MODULE = "orthos2.taskmanager.tasks.daily"
ARGUMENTS = "[[], {}]"
PRIORITY = 10

# (name, enabled). DailyMachineChecks scans every machine, so it is opt-in.
SEEDED_TASKS = [
    ("DailyCheckReservationExpirations", True),
    ("DailyMachineChecks", False),
]


def _task_hash(name):
    # Historical models don't run the custom save(), so compute the hash like BaseTask.generate_hash
    return sha1("{}{}{}".format(name, MODULE, ARGUMENTS).encode("utf-8")).hexdigest()


def seed_daily_tasks(apps, schema_editor):
    DailyTask = apps.get_model("taskmanager", "DailyTask")
    for name, enabled in SEEDED_TASKS:
        # Existing rows keep the admin's setting.
        DailyTask.objects.get_or_create(
            hash=_task_hash(name),
            defaults={
                "name": name,
                "module": MODULE,
                "arguments": ARGUMENTS,
                "enabled": enabled,
                "priority": PRIORITY,
            },
        )


def unseed_daily_tasks(apps, schema_editor):
    DailyTask = apps.get_model("taskmanager", "DailyTask")
    DailyTask.objects.filter(
        hash__in=[_task_hash(name) for name, _ in SEEDED_TASKS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("taskmanager", "0002_taskresult"),
    ]

    operations = [
        migrations.RunPython(seed_daily_tasks, unseed_daily_tasks),
    ]
