"""Matrix rows for a runbook plan that stopped itself and for one whose shadow period needs a
decision."""

from django.db import migrations

ROWS = [
    ("plan.paused", "subject", "in_app"),
    ("plan.paused", "manager", "in_app"),
    ("plan.progress", "subject", "in_app"),
]


def seed(apps, schema_editor):
    MatrixRule = apps.get_model("notifications", "MatrixRule")
    for event, kind, channel in ROWS:
        MatrixRule.objects.get_or_create(
            event=event,
            recipient_kind=kind,
            channel=channel,
            defaults={"default_on": True, "mandatory": False},
        )


def unseed(apps, schema_editor):
    MatrixRule = apps.get_model("notifications", "MatrixRule")
    MatrixRule.objects.filter(event__in={event for event, _, _ in ROWS}).delete()


class Migration(migrations.Migration):
    dependencies = [("notifications", "0010_plan_needs_person")]

    operations = [migrations.RunPython(seed, unseed)]
