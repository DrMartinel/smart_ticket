"""Seeds plan start_stopped_server v1 in draft: it acts only once a person has approved it, watched
it in shadow and turned it live (F23, ADR-0079)."""

from django.db import migrations

CONTEXT = [
    {"belief": "server.fault.present", "op": "is_false"},
    {"belief": "context.health.concern", "op": "eq", "value": "none"},
]


def seed(apps, schema_editor):
    Plan = apps.get_model("plans", "Plan")
    Runbook = apps.get_model("itsm_mock", "Runbook")
    runbook = Runbook.objects.filter(code="RB-START-SERVER").first()
    if runbook is None or Plan.objects.filter(code="start_stopped_server").exists():
        return
    Plan.objects.create(
        code="start_stopped_server",
        version=1,
        goal="server_running",
        runbook=runbook,
        context=CONTEXT,
        state="draft",
        reason="seeded with F23",
    )


class Migration(migrations.Migration):
    dependencies = [
        ("plans", "0001_initial"),
        ("itsm_mock", "0006_infra_runbook"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
