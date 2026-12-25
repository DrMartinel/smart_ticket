"""Keeps which tickets a loop run learned from (ADR-0083)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("plans", "0007_retire_ticked_versions")]

    operations = [
        migrations.AddField(
            model_name="planlooprun",
            name="source_tickets",
            field=models.JSONField(default=list),
        ),
    ]
