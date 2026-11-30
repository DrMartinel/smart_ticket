"""The seeded scenario workflows: Security, Mass incident, High priority and Human-reviewed, and the
blocked and escalated tickets that enter them at handoff (ADR-0061)."""

from __future__ import annotations

import itertools

import pytest

from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.lifecycle.domain.selection import ties
from apps.lifecycle.domain.vocabulary import Fallback, PipelineStatus
from apps.lifecycle.models import Workflow, WorkflowTrigger
from apps.lifecycle.services import engine
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.tests.conftest import make_ticket
from apps.lifecycle.tests.test_category_workflow import reload, workflow_of
from apps.lifecycle.tests.test_handoff_workflow import decided
from apps.review.models import ReviewItem
from apps.tickets.domain.router import Branch, ReasonCode
from apps.tickets.domain.router import RoutingDecision as Decision
from apps.tickets.models import Incident, IncidentStatus, Ticket
from apps.tickets.services.pipeline import _execute_or_enqueue

pytestmark = pytest.mark.django_db

SECURITY = "Security"
MASS_INCIDENT = "Mass incident"
HIGH_PRIORITY = "High priority"
HUMAN_REVIEWED = "Human-reviewed"


def named(name: str) -> Workflow:
    return Workflow.objects.get(name=name)


def block(ticket: Ticket) -> None:
    decided(ticket, Branch.BLOCK)
    decision = Decision.block(ReasonCode.INJECTION_DETECTED, alert_security=True)
    _execute_or_enqueue(ticket, None, decision, False)


def escalate(ticket: Ticket) -> None:
    decided(ticket, Branch.ESCALATE)
    _execute_or_enqueue(ticket, None, Decision.escalate(ReasonCode.MASS_INCIDENT), False)


def confirmed_incident() -> Incident:
    return Incident.objects.create(
        public_id="INC-2026-0601",
        title="Block storage latency",
        category="storage",
        severity="high",
        detected_by="human",
        status=IncidentStatus.CONFIRMED.value,
    )


def winner(category: str | None, branch: str | None, priority: str | None) -> str | None:
    """The scenario workflow that precedence gives these keys, none for the fallback."""
    security = Category.objects.filter(is_security=True, is_active=True).get().slug
    if category == security or branch == Branch.BLOCK.value:
        return SECURITY
    if branch == Branch.ESCALATE.value:
        return MASS_INCIDENT
    if priority in ("P1", "P2"):
        return HIGH_PRIORITY
    if branch == Branch.HITL.value:
        return HUMAN_REVIEWED
    return None


# ── failure paths ──


def test_a_blocked_ticket_whose_workflow_move_fails_stays_blocked_with_its_review_item(
    employee_user, monkeypatch
):
    def fail(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(engine.field_values, "carry_over", fail)
    ticket = make_ticket(employee_user, at=PipelineStatus.NEW)

    block(ticket)

    assert reload(ticket).status == PipelineStatus.BLOCKED.value
    assert workflow_of(ticket) == Workflow.objects.default()
    assert ReviewItem.objects.get(ticket=ticket).queue == "injection"
    skip = AuditLog.objects.get(event="category_workflow_skipped").payload
    assert (skip["reason"], skip["error"]) == ("error", "RuntimeError")


def test_an_escalated_ticket_whose_workflow_move_fails_still_joins_its_incident(
    employee_user, monkeypatch
):
    def fail(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(engine.field_values, "carry_over", fail)
    ticket = make_ticket(employee_user, at=PipelineStatus.NEW)
    Ticket.objects.filter(pk=ticket.pk).update(incident=confirmed_incident())

    escalate(reload(ticket))

    assert reload(ticket).status == PipelineStatus.ESCALATED.value
    assert workflow_of(ticket) == Workflow.objects.default()
    assert not ReviewItem.objects.filter(ticket=ticket).exists()


def test_a_strict_workflow_needs_no_way_out_of_blocked(strict):
    dead_ends = workflow_config.category_dead_ends(strict.workflow)

    assert PipelineStatus.BLOCKED.value not in dead_ends
    assert PipelineStatus.ESCALATED.value in dead_ends


# ── blocked and escalated tickets enter their workflow ──


def test_a_blocked_ticket_enters_the_security_workflow_at_blocked(employee_user):
    ticket = make_ticket(employee_user, at=PipelineStatus.NEW)

    block(ticket)

    assert workflow_of(ticket) == named(SECURITY)
    assert reload(ticket).status == PipelineStatus.BLOCKED.value
    assert ReviewItem.objects.get(ticket=ticket).queue == "injection"


def test_an_escalated_ticket_attached_to_an_incident_enters_the_mass_incident_workflow(
    employee_user,
):
    ticket = make_ticket(employee_user, at=PipelineStatus.NEW)
    Ticket.objects.filter(pk=ticket.pk).update(incident=confirmed_incident())

    escalate(reload(ticket))

    assert workflow_of(ticket) == named(MASS_INCIDENT)
    assert reload(ticket).status == PipelineStatus.ESCALATED.value
    assert not ReviewItem.objects.filter(ticket=ticket).exists()


def test_an_escalated_ticket_with_no_incident_enters_mass_incident_with_its_review_item(
    employee_user,
):
    ticket = make_ticket(employee_user, at=PipelineStatus.NEW)

    escalate(ticket)

    assert workflow_of(ticket) == named(MASS_INCIDENT)
    assert ReviewItem.objects.get(ticket=ticket).queue == "low_confidence"


# ── the seeded triggers ──


def test_the_seeded_triggers_tie_on_no_ticket():
    assert ties(list(WorkflowTrigger.objects.all())) == []


def test_every_ticket_enters_the_workflow_precedence_gives_it():
    categories = [None, *Category.objects.active().values_list("slug", flat=True)]
    branches = [None, *(b.value for b in Branch)]
    priorities = [None, "P1", "P2", "P3", "P4"]
    names = dict(Workflow.objects.values_list("id", "name"))

    wrong = []
    for keys in itertools.product(categories, branches, priorities):
        selection = lifecycle.choose_workflow(*keys)
        expected = winner(*keys)
        if expected is None:
            fallback = Fallback.CURRENT.value if keys[0] is None else Fallback.DEFAULT.value
            if selection.selected_by != fallback:
                wrong.append((keys, fallback, selection.selected_by))
        elif selection.workflow_id is None or names[selection.workflow_id] != expected:
            wrong.append((keys, expected, selection.selected_by))

    assert wrong == []


def test_every_scenario_workflow_has_the_pipeline_statuses():
    for name in (SECURITY, MASS_INCIDENT, HIGH_PRIORITY, HUMAN_REVIEWED):
        keys = set(named(name).statuses.values_list("key", flat=True))
        assert {s.value for s in PipelineStatus} <= keys, name


def test_every_scenario_workflow_can_resolve_a_ticket():
    for name in (SECURITY, MASS_INCIDENT, HIGH_PRIORITY, HUMAN_REVIEWED):
        assert named(name).statuses.filter(kind="completed").exists(), name


def moves(name: str) -> set[tuple[str, str]]:
    """Every move a workflow's transitions draw, a two-way one in both directions."""
    drawn = set()
    for t in named(name).transitions.select_related("from_status", "to_status"):
        drawn.add((t.from_status.key, t.to_status.key))
        if t.is_bidirectional:
            drawn.add((t.to_status.key, t.from_status.key))
    return drawn


@pytest.mark.parametrize(
    ("name", "wait"), [(HIGH_PRIORITY, "on_hold"), (HUMAN_REVIEWED, "waiting_on_requester")]
)
def test_a_waiting_status_is_a_side_state_not_the_way_to_resolved(name, wait):
    drawn = moves(name)

    assert {("in_progress", wait), (wait, "in_progress"), ("in_progress", "resolved")} <= drawn
    assert (wait, "resolved") not in drawn
