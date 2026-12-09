# Liviere/plane fork: alerts (plane/liviere/alerts). Only new tables of our own (liviere_alert*), their indexes and
# the django_celery_beat row of the periodic task repeating critical alerts (every minute, like 0002).

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

TASK_NAME = "plane.liviere.tasks.repeat_alert_notifications"
SCHEDULE_NAME = "liviere: repeat critical alerts"


def schedule_repeats(apps, schema_editor):
    IntervalSchedule = apps.get_model("django_celery_beat", "IntervalSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    every_minute, _ = IntervalSchedule.objects.get_or_create(every=1, period="minutes")
    PeriodicTask.objects.update_or_create(
        name=SCHEDULE_NAME,
        defaults={"task": TASK_NAME, "interval": every_minute, "enabled": True},
    )


def unschedule_repeats(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(name=SCHEDULE_NAME).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0125_reset_project_deploy_board_identity"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("liviere", "0011_missing_summary_reminders"),
    ]

    operations = [
        migrations.CreateModel(
            name="AlertSettings",
            fields=[
                (
                    "project",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="+",
                        serialize=False,
                        to="db.project",
                    ),
                ),
                ("enabled", models.BooleanField(default=False)),
                ("email_recipients", models.JSONField(default=list)),
                ("critical_repeat_minutes", models.PositiveSmallIntegerField(default=60)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "updated_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"db_table": "liviere_alert_settings"},
        ),
        migrations.CreateModel(
            name="Alert",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("level", models.CharField(max_length=10)),
                ("status", models.CharField(max_length=15)),
                ("title", models.CharField(max_length=200)),
                ("body", models.TextField(blank=True, default="")),
                ("source", models.CharField(max_length=100, null=True)),
                ("key", models.CharField(max_length=200, null=True)),
                ("occurrences", models.PositiveIntegerField(default=1)),
                ("first_seen_at", models.DateTimeField()),
                ("last_seen_at", models.DateTimeField()),
                ("email_to", models.JSONField(null=True)),
                ("acknowledged_at", models.DateTimeField(null=True)),
                ("resolved_at", models.DateTimeField(null=True)),
                ("notify_count", models.PositiveIntegerField(default=0)),
                ("last_notified_at", models.DateTimeField(null=True)),
                ("next_notify_at", models.DateTimeField(null=True)),
                (
                    "acknowledged_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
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
                    "resolved_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.workspace"),
                ),
            ],
            options={
                "db_table": "liviere_alerts",
                "indexes": [
                    models.Index(fields=["project", "-last_seen_at"], name="liviere_alert_project_seen"),
                    models.Index(fields=["project", "status"], name="liviere_alert_project_status"),
                    models.Index(
                        condition=models.Q(next_notify_at__isnull=False),
                        fields=["next_notify_at"],
                        name="liviere_alert_due",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(key__isnull=False, status__in=["open", "acknowledged"]),
                        fields=("project", "key"),
                        name="liviere_alert_holding_key",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="AlertPushOptOut",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "project",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.project"),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.workspace"),
                ),
            ],
            options={
                "db_table": "liviere_alert_push_opt_outs",
                "constraints": [models.UniqueConstraint(fields=("user", "project"), name="liviere_alert_push_opt_out")],
            },
        ),
        migrations.RunPython(schedule_repeats, unschedule_repeats),
    ]
