"""Moves every ticket still waiting on its requester to `pending_review` with a review item
(ADR-0060)."""

from django.db import migrations
from django.utils import timezone


def pending_review_of(apps, workflow):
    """The workflow's `pending_review` status, created from the default's if it has none."""
    WorkflowStatus = apps.get_model("lifecycle", "WorkflowStatus")
    found = WorkflowStatus.objects.filter(workflow=workflow, key="pending_review").first()
    if found is not None:
        return found
    template = WorkflowStatus.objects.filter(
        workflow__is_default=True, key="pending_review"
    ).first()
    return WorkflowStatus.objects.create(
        workflow=workflow,
        key="pending_review",
        kind=template.kind if template else "active",
        name=template.name if template else "Pending review",
        color=template.color if template else "#3B82F6",
        order=template.order if template else 0,
    )


def hand_to_people(apps, schema_editor):
    Ticket = apps.get_model("tickets", "Ticket")
    RoutingDecision = apps.get_model("tickets", "RoutingDecision")
    Workflow = apps.get_model("lifecycle", "Workflow")
    Transfer = apps.get_model("lifecycle", "Transfer")
    ReviewItem = apps.get_model("review", "ReviewItem")
    AuditLog = apps.get_model("audit", "AuditLog")
    now = timezone.now()
    for ticket in Ticket.objects.filter(status="awaiting_requester").select_related(
        "workflow_status"
    ):
        before = ticket.workflow_status
        workflow = before.workflow if before else Workflow.objects.filter(is_default=True).first()
        target = pending_review_of(apps, workflow)
        transfer = Transfer.objects.create(
            ticket=ticket,
            trigger="system",
            before_status=before,
            after_status=target,
            state="completed",
            committed_at=now,
            finished_at=now,
        )
        ticket.workflow_status = target
        ticket.status = target.key
        ticket.version += 1
        ticket.held_decision = None
        ticket.save(update_fields=["workflow_status", "status", "version", "held_decision"])
        latest = RoutingDecision.objects.filter(ticket=ticket).order_by("-decided_at").first()
        ReviewItem.objects.create(
            ticket=ticket,
            ai_run_id=latest.ai_run_id if latest else None,
            queue="low_confidence",
            priority=3,
        )
        AuditLog.objects.create(
            actor_type="system",
            event="ticket_status_changed",
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "transfer": str(transfer.id),
                "trigger": "system",
                "direction": None,
                "transition": None,
                "old": {"status": before.key, "status_name": before.name} if before else None,
                "new": {"status": target.key, "status_name": target.name},
                "reason": "ADR-0060: no chat ticket waits for its requester",
                "sla_clocks": "not started by the migration",
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0021_agent_guard_unmet"),
        ("lifecycle", "0009_workflow_triggers"),
        ("review", "0005_backfill_confirmed_category"),
        ("audit", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(hand_to_people, migrations.RunPython.noop),
    ]
