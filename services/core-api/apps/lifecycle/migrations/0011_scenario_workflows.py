"""Seeds the Security, Mass incident, High priority and Human-reviewed workflows and the triggers
that choose them, and stops if a trigger already there would tie with them (ADR-0061). Reversed, it
deletes them."""

import itertools

from django.db import migrations

REASON = "Seeded scenario workflow (ADR-0061)"
PIPELINE_KEYS = ("new", "pending_review", "blocked", "escalated", "auto_routed", "reopened")
# Stands for the active security category's slug in TRIGGERS.
SECURITY = "\0security"

SECURITY_WF = "Security"
MASS_INCIDENT_WF = "Mass incident"
HIGH_PRIORITY_WF = "High priority"
HUMAN_REVIEWED_WF = "Human-reviewed"

# name, description, its own statuses: key, name, kind, colour, pauses_sla
WORKFLOWS = [
    (
        SECURITY_WF,
        "Blocked tickets (prompt injection, critical PII) and security-category tickets.",
        [
            ("investigating", "Investigating", "active", "#EF4444", False),
            ("contained", "Contained", "active", "#F59E0B", False),
            ("resolved", "Resolved", "completed", "#22C55E", False),
            ("closed", "Closed", "completed", "#64748B", False),
        ],
    ),
    (
        MASS_INCIDENT_WF,
        "Tickets the router escalated as part of a mass incident.",
        [
            ("investigating", "Investigating", "active", "#DC2626", False),
            ("mitigated", "Mitigated", "active", "#F59E0B", False),
            ("resolved", "Resolved", "completed", "#22C55E", False),
            ("closed", "Closed", "completed", "#64748B", False),
        ],
    ),
    (
        HIGH_PRIORITY_WF,
        "P1 and P2 tickets.",
        [
            ("in_progress", "In progress", "active", "#F59E0B", False),
            ("on_hold", "On hold", "active", "#8B5CF6", False),
            ("resolved", "Resolved", "completed", "#22C55E", False),
            ("closed", "Closed", "completed", "#64748B", False),
        ],
    ),
    (
        HUMAN_REVIEWED_WF,
        "Tickets a reviewer handed off, or held back from automatic routing.",
        [
            ("in_progress", "In progress", "active", "#F59E0B", False),
            ("waiting_on_requester", "Waiting on requester", "active", "#A78BFA", True),
            ("resolved", "Resolved", "completed", "#22C55E", False),
            ("closed", "Closed", "completed", "#64748B", False),
        ],
    ),
]

# The pipeline status each workflow's tickets arrive at, then its own statuses in order.
ENTRIES = {
    SECURITY_WF: ("blocked", "pending_review", "auto_routed", "reopened"),
    MASS_INCIDENT_WF: ("escalated", "pending_review", "reopened"),
    HIGH_PRIORITY_WF: ("auto_routed", "pending_review", "reopened"),
    HUMAN_REVIEWED_WF: ("pending_review", "reopened"),
}

# category, branch, priority -> workflow. Precedence: Security > Mass incident > High priority >
# Human-reviewed; the two- and three-key triggers send the tickets two one-key triggers share to
# the one first in that order.
TRIGGERS = [
    ((SECURITY, None, None), SECURITY_WF),
    ((None, "block", None), SECURITY_WF),
    ((None, "escalate", None), MASS_INCIDENT_WF),
    ((None, None, "P1"), HIGH_PRIORITY_WF),
    ((None, None, "P2"), HIGH_PRIORITY_WF),
    ((None, "hitl", None), HUMAN_REVIEWED_WF),
    ((SECURITY, "escalate", None), SECURITY_WF),
    ((SECURITY, "hitl", None), SECURITY_WF),
    ((SECURITY, None, "P1"), SECURITY_WF),
    ((SECURITY, None, "P2"), SECURITY_WF),
    ((None, "block", "P1"), SECURITY_WF),
    ((None, "block", "P2"), SECURITY_WF),
    ((None, "escalate", "P1"), MASS_INCIDENT_WF),
    ((None, "escalate", "P2"), MASS_INCIDENT_WF),
    ((None, "hitl", "P1"), HIGH_PRIORITY_WF),
    ((None, "hitl", "P2"), HIGH_PRIORITY_WF),
    ((SECURITY, "escalate", "P1"), SECURITY_WF),
    ((SECURITY, "escalate", "P2"), SECURITY_WF),
    ((SECURITY, "hitl", "P1"), SECURITY_WF),
    ((SECURITY, "hitl", "P2"), SECURITY_WF),
]


def ties(triggers):
    """The keys two workflows' most specific matching triggers both match, a key no trigger names
    standing for every value no trigger names."""
    named = [
        sorted({k for k in values if k is not None}) for values in zip(*(t for t, _ in triggers))
    ]
    found = []
    for ticket in itertools.product(*([None, *values] for values in named)):
        matching = [
            (keys, w)
            for keys, w in triggers
            if all(k is None or k == v for k, v in zip(keys, ticket))
        ]
        if not matching:
            continue
        best = max(sum(k is not None for k in keys) for keys, _ in matching)
        workflows = {w for keys, w in matching if sum(k is not None for k in keys) == best}
        if len(workflows) > 1:
            found.append((ticket, sorted(workflows, key=str)))
    return found


def seed(apps, schema_editor):
    Workflow = apps.get_model("lifecycle", "Workflow")
    WorkflowStatus = apps.get_model("lifecycle", "WorkflowStatus")
    Transition = apps.get_model("lifecycle", "Transition")
    WorkflowTrigger = apps.get_model("lifecycle", "WorkflowTrigger")
    Category = apps.get_model("categories", "Category")

    taken = sorted(
        Workflow.objects.filter(name__in=[name for name, _, _ in WORKFLOWS]).values_list(
            "name", flat=True
        )
    )
    if taken:
        raise RuntimeError(
            f"cannot seed the scenario workflows: {', '.join(taken)} already exist; rename them, "
            "then migrate again"
        )
    template = list(
        WorkflowStatus.objects.filter(workflow__is_default=True, key__in=PIPELINE_KEYS).order_by(
            "order"
        )
    )
    security = (
        Category.objects.filter(is_security=True, is_active=True)
        .order_by("sort_order", "slug")
        .values_list("slug", flat=True)
        .first()
    )

    made = {}
    for name, description, own in WORKFLOWS:
        workflow = Workflow.objects.create(
            name=name, description=description, transition_policy="open", is_default=False
        )
        made[name] = workflow
        statuses = {}
        for s in template:
            statuses[s.key] = WorkflowStatus.objects.create(
                workflow=workflow,
                kind=s.kind,
                key=s.key,
                name=s.name,
                color=s.color,
                order=s.order,
                pauses_sla=s.pauses_sla,
            )
        last = max((s.order for s in template), default=0)
        for offset, (key, label, kind, color, pauses) in enumerate(own, start=1):
            statuses[key] = WorkflowStatus.objects.create(
                workflow=workflow,
                kind=kind,
                key=key,
                name=label,
                color=color,
                order=last + offset,
                pauses_sla=pauses,
            )
        first = own[0][0]
        for entry in ENTRIES[name]:
            Transition.objects.create(
                workflow=workflow,
                from_status=statuses[entry],
                to_status=statuses[first],
                name=f"Start {own[0][1].lower()}",
            )
        for (a, a_name, *_), (b, b_name, *_) in itertools.pairwise(own):
            Transition.objects.create(
                workflow=workflow,
                from_status=statuses[a],
                to_status=statuses[b],
                name=b_name,
            )

    for (category, branch, priority), name in TRIGGERS:
        if category == SECURITY:
            if security is None:
                continue
            category = security
        WorkflowTrigger.objects.create(
            workflow=made[name],
            category_id=category,
            branch=branch,
            priority=priority,
            change_reason=REASON,
        )

    active = [
        ((t.category_id, t.branch, t.priority), t.workflow_id)
        for t in WorkflowTrigger.objects.filter(is_active=True)
    ]
    found = ties(active)
    if found:
        names = dict(Workflow.objects.values_list("id", "name"))
        shown = "; ".join(
            f"{ticket}: {', '.join(names[w] for w in workflows)}" for ticket, workflows in found
        )
        raise RuntimeError(
            "the scenario workflows' triggers tie with triggers already there on these tickets "
            f"(category, branch, priority: workflows); change those triggers, then migrate again: "
            f"{shown}"
        )


def unseed(apps, schema_editor):
    Workflow = apps.get_model("lifecycle", "Workflow")
    ids = list(
        Workflow.objects.filter(name__in=[name for name, _, _ in WORKFLOWS]).values_list(
            "id", flat=True
        )
    )
    if not ids:
        return
    with schema_editor.connection.cursor() as cursor:
        for model in ("WorkflowTrigger", "Transition", "WorkflowStatus", "Workflow"):
            meta = apps.get_model("lifecycle", model)._meta
            column = "id" if model == "Workflow" else "workflow_id"
            cursor.execute(
                f"DELETE FROM {schema_editor.quote_name(meta.db_table)} WHERE {column} = ANY(%s)",
                [ids],
            )


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0006_cloud_categories"),
        ("lifecycle", "0010_drop_clarify_and_auto_reply_statuses"),
    ]

    operations = [migrations.RunPython(seed, unseed)]
