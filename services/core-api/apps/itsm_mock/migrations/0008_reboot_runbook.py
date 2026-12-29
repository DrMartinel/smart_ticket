"""The RB-REBOOT-SERVER runbook, unapproved until a manager approves it (F23, ADR-0084)."""

from django.db import migrations

REBOOT = {
    "title": "Reboot a crashed server",
    "executor": "infra",
    "config": {"change": "hard_reboot"},
    "required_fields": [],
    "target_rule": "any",
    "risk": "medium",
}


def seed(apps, schema_editor):
    Runbook = apps.get_model("itsm_mock", "Runbook")
    Runbook.objects.get_or_create(code="RB-REBOOT-SERVER", defaults=REBOOT)


class Migration(migrations.Migration):
    dependencies = [("itsm_mock", "0007_drop_execution_status")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
