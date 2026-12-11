# Liviere/plane fork: flows of alerts (plane/liviere/alerts/rules.py). A column on our own table liviere_alerts
# and two on liviere_alert_settings; no upstream table is changed. Existing alerts keep the behaviour they were created
# with: logs "none" (closed at once), the rest "full"; existing settings get the defaults (log "none", info
# "acknowledge"), which apply to new reports only.

from django.conf import settings
from django.db import migrations, models


def set_existing_flows(apps, schema_editor):
    """Logs were closed at once before flows; every other alert had the full flow (the column default)."""
    Alert = apps.get_model("liviere", "Alert")
    Alert.objects.filter(level="log").update(flow="none")


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0125_reset_project_deploy_board_identity"),
        ("liviere", "0014_alert_email_limit"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="alert",
            name="flow",
            field=models.CharField(default="full", max_length=12),
            preserve_default=False,
        ),
        migrations.RunPython(set_existing_flows, migrations.RunPython.noop),
        migrations.AddField(
            model_name="alertsettings",
            name="info_flow",
            field=models.CharField(default="acknowledge", max_length=12),
        ),
        migrations.AddField(
            model_name="alertsettings",
            name="log_flow",
            field=models.CharField(default="none", max_length=12),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=models.Q(("flow__in", ["none", "acknowledge", "full"])),
                name="liviere_alert_flow_known",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("log_flow__in", ["none", "acknowledge", "full"])),
                name="liviere_alert_settings_log_flow",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("info_flow__in", ["none", "acknowledge", "full"])),
                name="liviere_alert_settings_info_flow",
            ),
        ),
    ]
