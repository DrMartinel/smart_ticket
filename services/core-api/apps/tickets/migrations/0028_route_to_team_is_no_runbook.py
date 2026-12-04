"""Renames the stored `route_to_team` proposals to `no_runbook` (ADR-0071)."""

from django.db import migrations


def rename(apps, schema_editor):
    AiRun = apps.get_model("tickets", "AiRun")
    for run in AiRun.objects.filter(proposed_draft__proposed_intent="route_to_team"):
        run.proposed_draft["proposed_intent"] = "no_runbook"
        run.save(update_fields=["proposed_draft"])


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0027_drop_trust_score_and_self_confidence"),
    ]

    operations = [
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
