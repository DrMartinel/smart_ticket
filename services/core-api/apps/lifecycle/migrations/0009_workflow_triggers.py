"""Replaces the ordered workflow rules with each workflow's triggers, and turns every category's
workflow into a trigger on that category (ADR-0058)."""

import itertools
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

REASON = "Moved from the workflow rules and the categories' workflows (ADR-0058)"


def ties(keyed):
    """The (category, branch, priority) a ticket could have that two workflows' most specific
    triggers both match, for `keyed` as ((category, branch, priority), workflow_id) pairs."""
    named = [sorted({k for k in values if k is not None}) for values in zip(*(k for k, _ in keyed))]
    found = []
    for ticket in itertools.product(*([None, *values] for values in named)):
        matching = [
            (keys, workflow)
            for keys, workflow in keyed
            if all(key is None or key == value for key, value in zip(keys, ticket))
        ]
        if not matching:
            continue
        best = max(sum(k is not None for k in keys) for keys, _ in matching)
        workflows = {w for keys, w in matching if sum(k is not None for k in keys) == best}
        if len(workflows) > 1:
            found.append(ticket)
    return found


def to_triggers(apps, schema_editor):
    WorkflowRule = apps.get_model("lifecycle", "WorkflowRule")
    WorkflowTrigger = apps.get_model("lifecycle", "WorkflowTrigger")
    Category = apps.get_model("categories", "Category")
    for rule in WorkflowRule.objects.order_by("order"):
        WorkflowTrigger.objects.create(
            workflow_id=rule.workflow_id,
            category_id=rule.category_id,
            branch=rule.branch,
            priority=rule.priority,
            is_active=rule.is_active,
            changed_by_id=rule.changed_by_id,
            change_reason=rule.change_reason,
        )
    for category in Category.objects.exclude(workflow=None):
        WorkflowTrigger.objects.create(
            workflow_id=category.workflow_id, category_id=category.slug, change_reason=REASON
        )
    active = [
        ((t.category_id, t.branch, t.priority), t.workflow_id)
        for t in WorkflowTrigger.objects.filter(is_active=True)
    ]
    found = ties(active)
    if found:
        raise RuntimeError(
            "these tickets would match two workflows' triggers equally; change the workflow rules "
            f"or the categories' workflows so one is more specific, then migrate again: {found}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0004_category_workflow"),
        ("lifecycle", "0008_workflow_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="WorkflowTrigger",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("branch", models.CharField(blank=True, max_length=20, null=True)),
                (
                    "priority",
                    models.CharField(
                        blank=True,
                        choices=[("P1", "P1"), ("P2", "P2"), ("P3", "P3"), ("P4", "P4")],
                        max_length=2,
                        null=True,
                    ),
                ),
                ("is_active", models.BooleanField(default=True)),
                ("change_reason", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "category",
                    models.ForeignKey(
                        blank=True,
                        db_column="category",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="workflow_triggers",
                        to="categories.category",
                        to_field="slug",
                    ),
                ),
                (
                    "changed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "workflow",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="triggers",
                        to="lifecycle.workflow",
                    ),
                ),
            ],
            options={"db_table": "workflow_triggers", "abstract": False},
        ),
        migrations.RunPython(to_triggers, migrations.RunPython.noop),
        migrations.DeleteModel(name="WorkflowRule"),
    ]
