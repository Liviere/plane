# Liviere/plane fork: scopes of API keys (plane/liviere/api_scopes). Only a new table of our own
# (liviere_api_token_scopes); the upstream table api_tokens is not changed.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0125_reset_project_deploy_board_identity"),
        ("liviere", "0012_alerts"),
    ]

    operations = [
        migrations.CreateModel(
            name="ApiTokenScope",
            fields=[
                (
                    "api_token",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="+",
                        serialize=False,
                        to="db.apitoken",
                    ),
                ),
                ("scope", models.CharField(max_length=20)),
                ("pinned", models.BooleanField(default=False)),
                ("workspace_id", models.UUIDField(null=True)),
                ("project_ids", models.JSONField(default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "db_table": "liviere_api_token_scopes",
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("scope__in", ["read_only", "alerts"])),
                        name="liviere_api_token_scope_known",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("scope", "alerts"), _negated=True), ("pinned", True), _connector="OR"
                        ),
                        name="liviere_api_token_scope_alerts_pinned",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("pinned", False), ("workspace_id__isnull", False), _connector="OR"),
                        name="liviere_api_token_scope_pinned_workspace",
                    ),
                ],
            },
        ),
    ]
