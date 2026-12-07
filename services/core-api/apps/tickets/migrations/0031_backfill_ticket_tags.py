# Generated manually to backfill TicketTag rows from legacy Ticket.category values.

from django.db import migrations


def backfill_ticket_tags(apps, schema_editor):
    Ticket = apps.get_model("tickets", "Ticket")
    TicketTag = apps.get_model("tickets", "TicketTag")
    Category = apps.get_model("categories", "Category")

    tags_by_slug = {c.slug: c.id for c in Category.objects.all()}
    if not tags_by_slug:
        return

    existing = set(
        TicketTag.objects.filter(is_primary=True).values_list("ticket_id", flat=True)
    )
    batch = []
    for ticket_id, category_slug in (
        Ticket.objects.exclude(category__isnull=True)
        .exclude(category="")
        .values_list("id", "category")
        .iterator(chunk_size=1000)
    ):
        if ticket_id in existing:
            continue
        tag_id = tags_by_slug.get(category_slug)
        if tag_id is None:
            continue
        batch.append(
            TicketTag(
                ticket_id=ticket_id,
                tag_id=tag_id,
                is_primary=True,
                confidence=None,
                source="migration",
            )
        )
        if len(batch) >= 500:
            TicketTag.objects.bulk_create(batch, ignore_conflicts=True)
            batch.clear()
    if batch:
        TicketTag.objects.bulk_create(batch, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ("tickets", "0030_tickettag"),
        ("categories", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(backfill_ticket_tags, migrations.RunPython.noop),
    ]
