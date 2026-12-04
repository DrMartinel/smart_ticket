"""Adds `Ticket.accepted_at`, set on the tickets whose owner has already worked them."""

from django.db import migrations, models
from django.db.models import Min


def accept_worked_tickets(apps, schema_editor):
    Ticket = apps.get_model("tickets", "Ticket")
    TicketComment = apps.get_model("tickets", "TicketComment")
    Transfer = apps.get_model("lifecycle", "Transfer")

    for ticket in Ticket.objects.filter(assigned_to__isnull=False).iterator():
        times = [
            TicketComment.objects.filter(ticket=ticket, author_id=ticket.assigned_to_id).aggregate(
                at=Min("created_at")
            )["at"],
            Transfer.objects.filter(ticket=ticket, actor_id=ticket.assigned_to_id).aggregate(
                at=Min("created_at")
            )["at"],
            ticket.resolved_at,
        ]
        worked = [t for t in times if t is not None]
        if worked:
            Ticket.objects.filter(pk=ticket.pk).update(accepted_at=min(worked))


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0028_route_to_team_is_no_runbook"),
        ("lifecycle", "0016_security_replaces_owner"),
    ]

    operations = [
        migrations.AddField(
            model_name="ticket",
            name="accepted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(accept_worked_tickets, migrations.RunPython.noop),
    ]
