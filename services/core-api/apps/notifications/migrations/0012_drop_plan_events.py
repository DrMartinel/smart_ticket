"""Drops the matrix rows, preferences and templates of the three runbook plan events (ADR-0086)."""

from django.db import migrations

EVENTS = ("plan.needs_person", "plan.paused", "plan.progress")


def drop(apps, schema_editor):
    for model in ("MatrixRule", "Preference", "Template"):
        apps.get_model("notifications", model).objects.filter(event__in=EVENTS).delete()


class Migration(migrations.Migration):
    dependencies = [("notifications", "0011_plan_paused_and_progress")]

    operations = [migrations.RunPython(drop, migrations.RunPython.noop)]
