"""Deletes the seeded start_stopped_server v1 where nobody tested, changed or improved it: a plan
is drafted from the tickets its runbook ran on (ADR-0083)."""

from django.db import migrations

CODE = "start_stopped_server"


def forward(apps, schema_editor):
    Plan = apps.get_model("plans", "Plan")
    if (
        Plan.objects.filter(code=CODE).exclude(version=1).exists()
        or apps.get_model("plans", "PlanLoopRun").objects.filter(code=CODE).exists()
    ):
        return
    Plan.objects.filter(
        code=CODE,
        version=1,
        state="draft",
        reason="seeded with F23",
        evaluations__isnull=True,
        intentions__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("plans", "0008_planlooprun_source_tickets")]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
