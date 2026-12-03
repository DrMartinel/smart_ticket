"""Gives each open ticket whose review someone claimed, and nobody owns, to that person, now that
taking a ticket and claiming its review are one step (ADR-0065)."""

from django.db import migrations


def own(apps, schema_editor):
    ReviewItem = apps.get_model("review", "ReviewItem")
    claimed = ReviewItem.objects.filter(
        state="claimed",
        comment__isnull=True,
        claimed_by__isnull=False,
        ticket__assigned_to__isnull=True,
        ticket__resolved_at__isnull=True,
    ).order_by("claimed_at")
    for item in claimed.select_related("ticket"):
        item.ticket.assigned_to_id = item.claimed_by_id
        item.ticket.save(update_fields=["assigned_to"])


class Migration(migrations.Migration):
    dependencies = [
        ("review", "0006_drop_clarification_queue"),
        ("tickets", "0023_drop_clarifications"),
    ]

    operations = [migrations.RunPython(own, migrations.RunPython.noop)]
