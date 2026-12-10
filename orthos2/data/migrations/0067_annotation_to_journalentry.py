import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("data", "0066_bmc_status_fields"),
    ]

    operations = [
        migrations.RenameModel(old_name="Annotation", new_name="JournalEntry"),
        migrations.AlterModelOptions(
            name="journalentry",
            options={
                "ordering": ["-created"],
                "verbose_name_plural": "journal entries",
            },
        ),
        migrations.AlterField(
            model_name="journalentry",
            name="machine",
            field=models.ForeignKey(
                editable=False,
                on_delete=models.deletion.CASCADE,
                related_name="journal_entries",
                to="data.machine",
            ),
        ),
        migrations.AddField(
            model_name="journalentry",
            name="netbox_id",
            field=models.PositiveIntegerField(
                blank=True,
                editable=False,
                help_text="ID of the journal entry in NetBox. Empty if not yet uploaded to NetBox.",
                null=True,
                unique=True,
                verbose_name="NetBox ID",
            ),
        ),
        migrations.AddField(
            model_name="journalentry",
            name="kind",
            field=models.CharField(
                choices=[
                    ("info", "Info"),
                    ("success", "Success"),
                    ("warning", "Warning"),
                    ("danger", "Danger"),
                ],
                default="info",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="journalentry",
            name="text",
            field=models.TextField(),
        ),
        migrations.AlterField(
            model_name="journalentry",
            name="created",
            field=models.DateTimeField(
                default=django.utils.timezone.now, verbose_name="Created at"
            ),
        ),
    ]
