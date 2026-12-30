"""Moves the resolved tickets of the departments 0011 archived to their support layer, with the
report facts that name them (ADR-0067 amendment). The reverse does nothing."""

from django.db import migrations

# An archived department's slug, and its layer's.
LAYER_OF = {
    "other": "l1",
    "access": "l2",
    "billing": "l2",
    "compute": "l2",
    "network": "l2",
    "storage": "l2",
    "platform": "l3",
}


def join_layers(apps, schema_editor):
    Department = apps.get_model("accounts", "Department")
    Ticket = apps.get_model("tickets", "Ticket")
    TicketFacts = apps.get_model("reports", "TicketFacts")
    layers = {
        d.slug: d
        for d in Department.objects.filter(archived_at__isnull=True, slug__in=LAYER_OF.values())
    }
    for old in Department.objects.filter(archived_at__isnull=False, slug__in=LAYER_OF):
        layer = layers.get(LAYER_OF[old.slug])
        if layer is None:
            continue
        TicketFacts.objects.filter(ticket__team=old).update(team=layer.slug)
        Ticket.objects.filter(team=old).update(team=layer, assigned_team=layer.slug)


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0011_support_layers"),
        ("reports", "0003_drop_auto_replied"),
    ]

    operations = [migrations.RunPython(join_layers, migrations.RunPython.noop)]
