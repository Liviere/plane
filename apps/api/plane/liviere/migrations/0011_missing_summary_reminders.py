# Liviere/plane fork: reminders about missing day summaries (plane/liviere/activity/missing.py): a switch in
# our activity settings and a new table of days marked as not needing a summary. Only our own tables.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0125_reset_project_deploy_board_identity"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("liviere", "0010_decisions"),
    ]

    operations = [
        migrations.AddField(
            model_name="projectactivitysettings",
            name="remind_missing_summaries",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="ActivitySummaryDismissal",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("day", models.DateField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "dismissed_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.project"),
                ),
                (
                    "workspace",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.workspace"),
                ),
            ],
            options={
                "db_table": "liviere_activity_summary_dismissals",
                "constraints": [
                    models.UniqueConstraint(fields=("project", "day"), name="liviere_summary_dismissal_day")
                ],
            },
        ),
    ]
