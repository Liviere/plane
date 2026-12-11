# Liviere/plane fork: limit of alert e-mails (plane/liviere/alerts/email_limit.py). Two columns and an index on our own
# table liviere_alerts and a new table of our own (liviere_alert_email_sends); no upstream table is changed.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0125_reset_project_deploy_board_identity"),
        ("liviere", "0013_api_token_scopes"),
    ]

    operations = [
        migrations.AddField(
            model_name="alert",
            name="api_token_id",
            field=models.UUIDField(null=True),
        ),
        migrations.AddField(
            model_name="alert",
            name="email_deferred_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddIndex(
            model_name="alert",
            index=models.Index(
                condition=models.Q(("email_deferred_at__isnull", False)),
                fields=["project", "email_deferred_at"],
                name="liviere_alert_email_deferred",
            ),
        ),
        migrations.CreateModel(
            name="AlertEmailSend",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("api_token_id", models.UUIDField(null=True)),
                ("kind", models.CharField(max_length=10)),
                ("sent_at", models.DateTimeField()),
                (
                    "alert",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="liviere.alert",
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="db.project"),
                ),
            ],
            options={
                "db_table": "liviere_alert_email_sends",
                "indexes": [models.Index(fields=["project", "sent_at"], name="liviere_alert_send_window")],
            },
        ),
    ]
