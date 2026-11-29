"""Deletes the `awaiting_requester` and `auto_replied` statuses from each workflow that no ticket
or transfer names (ADR-0060). A status history still names stays, as an ordinary status."""

from django.db import migrations, transaction
from django.db.models import ProtectedError, Q

KEYS = ("awaiting_requester", "auto_replied")


def drop_unused(apps, schema_editor):
    WorkflowStatus = apps.get_model("lifecycle", "WorkflowStatus")
    Transfer = apps.get_model("lifecycle", "Transfer")
    Ticket = apps.get_model("tickets", "Ticket")
    for status in WorkflowStatus.objects.filter(key__in=KEYS):
        if Ticket.objects.filter(workflow_status=status).exists():
            continue
        if Transfer.objects.filter(Q(before_status=status) | Q(after_status=status)).exists():
            continue
        try:
            with transaction.atomic():
                status.delete()
        except ProtectedError:
            continue


class Migration(migrations.Migration):
    dependencies = [
        ("lifecycle", "0009_workflow_triggers"),
        ("tickets", "0022_drop_clarifications"),
    ]

    operations = [migrations.RunPython(drop_unused, migrations.RunPython.noop)]
