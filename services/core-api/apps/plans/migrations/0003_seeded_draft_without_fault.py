"""Drops the fault predicate from the seeded start_stopped_server v1 while nobody has used it: the
fault check is a fixed guard (ADR-0079)."""

from django.db import migrations

HEALTHY = {"belief": "context.health.concern", "op": "eq", "value": "none"}
SEEDED = [{"belief": "server.fault.present", "op": "is_false"}, HEALTHY]


def forward(apps, schema_editor):
    apps.get_model("plans", "Plan").objects.filter(
        code="start_stopped_server",
        version=1,
        state="draft",
        reason="seeded with F23",
        context=SEEDED,
        evaluations__isnull=True,
    ).update(context=[HEALTHY])


class Migration(migrations.Migration):
    dependencies = [("plans", "0002_seed_start_stopped_server")]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
