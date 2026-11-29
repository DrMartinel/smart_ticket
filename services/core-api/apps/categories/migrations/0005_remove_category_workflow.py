"""Drops the category's workflow, which a trigger on the category now carries (ADR-0058)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0004_category_workflow"),
        ("lifecycle", "0009_workflow_triggers"),
    ]

    operations = [
        migrations.RemoveField(model_name="category", name="workflow"),
    ]
