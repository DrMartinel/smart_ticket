"""The ADR-0060 data migrations: tickets.0022, review.0006, rollout.0008, accounts.0013 and
lifecycle.0010 hand what was waiting to people and keep what history names."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

BEFORE = [
    ("tickets", "0021_agent_guard_unmet"),
    ("lifecycle", "0009_workflow_triggers"),
    ("review", "0005_backfill_confirmed_category"),
    ("rollout", "0007_ticket_cues_flag"),
    ("accounts", "0012_role_delegable"),
]
SUBMIT = "urn:smart-ticket:perm:requester:submit"


def migrate(targets: list[tuple[str, str]]) -> Any:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


def latest() -> Any:
    executor = MigrationExecutor(connection)
    return migrate(executor.loader.graph.leaf_nodes())


@pytest.fixture(autouse=True)
def back_to_the_latest():
    yield
    latest()


@pytest.fixture
def old() -> Any:
    return migrate(BEFORE)


def status(apps: Any, key: str, kind: str = "backlog") -> Any:
    """The default workflow's status `key`, created as the old seed had it."""
    WorkflowStatus = apps.get_model("lifecycle", "WorkflowStatus")
    workflow = apps.get_model("lifecycle", "Workflow").objects.get(is_default=True)
    found, _ = WorkflowStatus.objects.get_or_create(
        workflow=workflow,
        key=key,
        defaults={"kind": kind, "name": key.replace("_", " ").title(), "color": "#9CA3AF"},
    )
    return found


def held_ticket(apps: Any, *, number: int = 1, at: str = "awaiting_requester") -> Any:
    """A chat ticket the pipeline held for its requester, with its run and decision."""
    reporter, _ = apps.get_model("accounts", "User").objects.get_or_create(
        username="lan.nt", defaults={"email": "lan@example.test", "password": "x"}
    )
    ticket = apps.get_model("tickets", "Ticket").objects.create(
        public_id=f"TKT-MIG-{number:03d}",
        reporter=reporter,
        subject_masked="VPN drops",
        body_masked="VPN drops every hour",
        pii_level="routine",
        source="chat",
        status=at,
        workflow_status=status(apps, at),
        held_decision={"branch": "hitl", "reason_code": "trust_below_route_threshold"},
    )
    run = apps.get_model("tickets", "AiRun").objects.create(
        ticket=ticket,
        idempotency_key=f"{ticket.id}:1",
        prompt_version="propose.v10",
        model="t",
        graph_version="t",
        trust_signals={},
    )
    apps.get_model("tickets", "RoutingDecision").objects.create(
        ticket=ticket,
        ai_run=run,
        branch="hitl",
        reason_code="trust_below_route_threshold",
        reason_detail="",
        thresholds_used={},
    )
    return ticket


def test_a_ticket_held_for_its_requester_reaches_a_person(old):
    held = held_ticket(old)

    new = latest()

    ticket = new.get_model("tickets", "Ticket").objects.get(pk=held.pk)
    assert (ticket.status, ticket.workflow_status.key) == ("pending_review", "pending_review")
    item = new.get_model("review", "ReviewItem").objects.get(ticket=ticket)
    assert (item.queue, item.state) == ("low_confidence", "pending")
    assert item.ai_run_id == ticket.ai_runs.get().id
    transfer = new.get_model("lifecycle", "Transfer").objects.get(ticket=ticket)
    assert (transfer.before_status.key, transfer.after_status.key) == (
        "awaiting_requester",
        "pending_review",
    )
    audit = new.get_model("audit", "AuditLog").objects.get(
        event="ticket_status_changed", ticket_id=ticket.id
    )
    assert audit.payload["transfer"] == str(transfer.id)


def test_a_held_ticket_with_no_workflow_status_lands_in_the_default_workflow(old):
    held = held_ticket(old)
    old.get_model("tickets", "Ticket").objects.filter(pk=held.pk).update(workflow_status=None)

    new = latest()

    ticket = new.get_model("tickets", "Ticket").objects.get(pk=held.pk)
    assert ticket.workflow_status.key == "pending_review"
    assert ticket.workflow_status.workflow.is_default


def test_a_ticket_not_held_is_left_as_it_is(old):
    other = held_ticket(old, at="pending_review")

    new = latest()

    ticket = new.get_model("tickets", "Ticket").objects.get(pk=other.pk)
    assert ticket.status == "pending_review"
    assert not new.get_model("review", "ReviewItem").objects.filter(ticket=ticket).exists()


def test_an_open_clarification_item_moves_and_a_decided_one_keeps_its_queue(old):
    ticket = held_ticket(old, at="pending_review")
    ReviewItem = old.get_model("review", "ReviewItem")
    waiting = ReviewItem.objects.create(ticket=ticket, queue="clarification", state="pending")
    done = ReviewItem.objects.create(ticket=ticket, queue="clarification", state="resolved")

    new = latest()

    queues = dict(new.get_model("review", "ReviewItem").objects.values_list("id", "queue"))
    assert (queues[waiting.id], queues[done.id]) == ("low_confidence", "clarification")


def test_the_removed_flags_and_their_gates_go(old):
    for branch in ("auto_reply", "requester_questions", "auto_route"):
        old.get_model("rollout", "RolloutFlag").objects.get_or_create(branch=branch)
    old.get_model("rollout", "RolloutGate").objects.get_or_create(
        branch="auto_reply",
        metric="holdout_precision",
        defaults={"phase": "P4", "comparator": "gte", "threshold": 0.95},
    )

    new = latest()

    flags = set(new.get_model("rollout", "RolloutFlag").objects.values_list("branch", flat=True))
    assert "auto_route" in flags
    assert flags.isdisjoint({"auto_reply", "requester_questions"})
    assert not new.get_model("rollout", "RolloutGate").objects.filter(branch="auto_reply").exists()


def test_a_custom_role_loses_only_the_submit_permission(old):
    role = old.get_model("accounts", "Role").objects.create(
        urn="urn:smart-ticket:role:custom:desk", name="Desk"
    )
    RolePermission = old.get_model("accounts", "RolePermission")
    RolePermission.objects.create(role=role, permission_urn=SUBMIT)
    RolePermission.objects.create(role=role, permission_urn="urn:smart-ticket:perm:requester:chat")

    new = latest()

    kept = new.get_model("accounts", "RolePermission").objects.filter(role_id=role.id)
    assert list(kept.values_list("permission_urn", flat=True)) == [
        "urn:smart-ticket:perm:requester:chat"
    ]


def test_a_removed_status_history_names_is_kept_and_an_unused_one_goes(old):
    held_ticket(old)
    status(old, "auto_replied", kind="completed")

    new = latest()

    keys = set(
        new.get_model("lifecycle", "WorkflowStatus")
        .objects.filter(workflow__is_default=True)
        .values_list("key", flat=True)
    )
    assert "awaiting_requester" in keys
    assert "auto_replied" not in keys
