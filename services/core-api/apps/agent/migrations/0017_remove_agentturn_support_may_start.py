"""Drops the servers a person let support start when they sent a turn's ticket (ADR-0083)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("agent", "0016_agentturn_support_may_start")]

    operations = [migrations.RemoveField(model_name="agentturn", name="support_may_start")]
