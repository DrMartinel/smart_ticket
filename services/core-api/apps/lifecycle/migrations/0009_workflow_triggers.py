"""Replaces the ordered workflow rules with each workflow's triggers, turns every category's
workflow into a trigger on that category, and stops if any ticket would then enter another
workflow (ADR-0058)."""

import itertools
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

REASON = "Moved from the workflow rules and the categories' workflows (ADR-0058)"
# A category no rule or category workflow names, unlike a ticket with no category.
OTHER = "\0other"
TIE = "tie"


def matches(keys, ticket):
    return all(key is None or key == value for key, value in zip(keys, ticket))


def old_choice(rules, picks, default, ticket):
    """The workflow ADR-0055 chose: the first active rule in order, else the category's, else the
    default; none, staying put, for a ticket with no category."""
    for keys, workflow in rules:
        if matches(keys, ticket):
            return workflow
    if ticket[0] is None:
        return None
    return picks.get(ticket[0], default)


def new_choice(triggers, default, ticket):
    """The workflow ADR-0058 chooses: the most specific active trigger, else the default; none for
    a ticket with no category; `TIE` when two workflows' triggers match it equally."""
    matching = [(keys, workflow) for keys, workflow in triggers if matches(keys, ticket)]
    if not matching:
        return None if ticket[0] is None else default
    best = max(sum(k is not None for k in keys) for keys, _ in matching)
    workflows = {w for keys, w in matching if sum(k is not None for k in keys) == best}
    return workflows.pop() if len(workflows) == 1 else TIE


def to_triggers(apps, schema_editor):
    WorkflowRule = apps.get_model("lifecycle", "WorkflowRule")
    WorkflowTrigger = apps.get_model("lifecycle", "WorkflowTrigger")
    Workflow = apps.get_model("lifecycle", "Workflow")
    Category = apps.get_model("categories", "Category")
    rules = list(WorkflowRule.objects.order_by("order"))
    picks = dict(Category.objects.exclude(workflow=None).values_list("slug", "workflow_id"))
    made = set()
    for rule in rules:
        keys = (rule.category_id, rule.branch, rule.priority)
        made.add((keys, rule.workflow_id, rule.is_active))
        WorkflowTrigger.objects.create(
            workflow_id=rule.workflow_id,
            category_id=rule.category_id,
            branch=rule.branch,
            priority=rule.priority,
            is_active=rule.is_active,
            changed_by_id=rule.changed_by_id,
            change_reason=rule.change_reason,
        )
    for slug, workflow_id in picks.items():
        if ((slug, None, None), workflow_id, True) in made:
            continue
        WorkflowTrigger.objects.create(
            workflow_id=workflow_id, category_id=slug, change_reason=REASON
        )

    default = Workflow.objects.filter(is_default=True).values_list("id", flat=True).first()
    active_rules = [
        ((r.category_id, r.branch, r.priority), r.workflow_id) for r in rules if r.is_active
    ]
    triggers = [
        ((t.category_id, t.branch, t.priority), t.workflow_id)
        for t in WorkflowTrigger.objects.filter(is_active=True)
    ]
    categories = sorted({k for (k, _, _), _ in active_rules if k is not None} | set(picks))
    branches = sorted({b for (_, b, _), _ in active_rules if b is not None})
    priorities = sorted({p for (_, _, p), _ in active_rules if p is not None})
    names = dict(Workflow.objects.values_list("id", "name"))
    changed = []
    for ticket in itertools.product(
        [None, OTHER, *categories], [None, *branches], [None, *priorities]
    ):
        before = old_choice(active_rules, picks, default, ticket)
        after = new_choice(triggers, default, ticket)
        if before != after:
            shown = tuple("(another)" if k == OTHER else k for k in ticket)
            changed.append(f"{shown}: {names.get(before, before)} -> {names.get(after, after)}")
    if changed:
        raise RuntimeError(
            "turning the workflow rules and the categories' workflows into triggers would change "
            "where these tickets go (category, branch, priority: before -> after); add a more "
            "specific rule or change one so both agree, then migrate again: " + "; ".join(changed)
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
