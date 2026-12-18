"""Matrix rows for the F23 event a runbook plan raises when it needs a person: the ticket's
assignee, its team lead and the person who turned the plan live."""

from django.db import migrations

ROWS = [
    ("plan.needs_person", "assignee", "in_app"),
    ("plan.needs_person", "team_lead", "in_app"),
    ("plan.needs_person", "subject", "in_app"),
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
    dependencies = [("notifications", "0009_ticket_no_lead")]

    operations = [migrations.RunPython(seed, unseed)]
