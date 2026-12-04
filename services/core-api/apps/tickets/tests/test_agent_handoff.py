"""
A ticket the agent handed to a person (F15 BR-F15-14, FR-F15-017). One the person confirmed with
nothing gone wrong (`agent_needs_staff`, `agent_unresolved`) is routed like any ticket; every other
reason is recorded on its route, or makes security hold it (ADR-0060, ADR-0066).
"""

import json

import pytest
from django.db import IntegrityError, transaction

from apps.incidents.services.incidents import incidents
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.models import RolloutFlag
from apps.rollout.testing import flags_off
from apps.security.models import SecurityAlert
from apps.security.services.alerts import security_alerts
from apps.accounts.models import Department
from apps.tickets.domain.router import AGENT_SECURITY_HANDOFFS
from apps.tickets.models import IncidentVerdict, Ticket, TicketSource
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.services.pipeline import route_waiting, ticket_process
from infrastructure.ai_engine import ai_engine
from infrastructure.dtos import (
    AIRunResponse,
    ClassificationSignals,
    EngineSignals,
    LLMProposalEnvelope,
    RetrievalSignals,
)


def _route_response(request_id: str, *, rerank_top1: float = 0.9) -> AIRunResponse:
    """ai-engine proposing a route on a confident `network` choice."""
    return AIRunResponse(
        request_id=request_id,
        graph_version="test",
        prompt_version="test",
        model="test",
        proposal=LLMProposalEnvelope.model_validate(
            {"proposed_intent": "route_to_team", "rationale": "r", "self_confidence": 80}
        ),
        signals=EngineSignals(
            retrieval=RetrievalSignals(
                rerank_top1=rerank_top1, rerank_margin=0.3, docs_above_floor=2, rerank_total=0.95
            ),
            classification=ClassificationSignals(
                category_choice="network", category_confidence=0.9
            ),
            injection_detected=False,
        ),
    )


@pytest.fixture
def engine_proposes_a_route(monkeypatch):
    monkeypatch.setattr(Ticket, "store_embedding", lambda *a: None)
    monkeypatch.setattr(incidents, "classify", lambda *a: IncidentVerdict(kind="unique"))
    monkeypatch.setattr(
        ai_engine,
        "analyze",
        lambda masked, request_id, categories, runbooks=None: _route_response(request_id),
    )


def _handed_off(
    reporter, reason: str | None = "agent_step_limit", summary: str | None = None
) -> Ticket:
    return Ticket.objects.create(
        public_id="TKT-TEST-AGENT-001",
        reporter=reporter,
        subject_masked="Reset my VPN profile",
        body_masked="Please reset my VPN profile, it keeps failing.",
        pii_level=PIILevel.ROUTINE.value,
        source=TicketSource.CHAT.value,
        agent_handoff_reason=reason,
        proposed_handoff_summary=summary,
    )


SUMMARY = "Customer asks to raise vol-db-01's IOPS quota; at 100 % of quota since 09:01"


# --- failure paths first ------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("reason", sorted(AGENT_SECURITY_HANDOFFS))
def test_security_holds_an_unsafe_handoff_and_can_release_it(
    employee_user, security_user, engine_proposes_a_route, reason
):
    ticket = _handed_off(employee_user, reason.value)

    ticket_process(str(ticket.id))

    ticket.refresh_from_db()
    assert (ticket.status, ticket.is_held_by_security()) == ("blocked", True)
    assert ticket.team == Department.objects.of_security()
    alert = SecurityAlert.objects.get(ticket=ticket)
    assert alert.kind == reason.value

    security_alerts.release(alert.id, security_user, "Checked: harmless")

    ticket.refresh_from_db()
    assert (ticket.status, ticket.is_held_by_security()) == ("pending_review", False)


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["agent_step_limit", "agent_tool_failed", "agent_guard_unmet"])
def test_a_failure_handoff_reaches_the_team_with_its_reason(
    employee_user, engine_proposes_a_route, reason
):
    ticket = _handed_off(employee_user, reason)

    ticket_process(str(ticket.id))

    ticket.refresh_from_db()
    decision = ticket.routing_decisions.get()
    assert (decision.branch, decision.reason_code) == ("auto_route", reason)
    assert (ticket.status, ticket.category) == ("auto_routed", "network")
    assert not ticket.review_items.exists()


# --- tickets already waiting (ADR-0066) ---------------------------------------


@pytest.fixture
def waiting(employee_user, engine_proposes_a_route) -> Ticket:
    """A ticket that waits in review, as one triaged before ADR-0066 does."""
    flags_off(FlagBranch.AUTO_ROUTE)
    ticket = _handed_off(employee_user, "agent_step_limit")
    ticket_process(str(ticket.id))
    ticket.routing_decisions.update(branch="hitl")
    return ticket


def flag_on() -> None:
    RolloutFlag.objects.filter(branch=FlagBranch.AUTO_ROUTE.value).update(state="on")


@pytest.mark.django_db
def test_a_waiting_ticket_is_routed_and_its_review_closed(waiting):
    flag_on()

    assert route_waiting(dry_run=False) == [(waiting.public_id, "network")]

    waiting.refresh_from_db()
    assert (waiting.status, waiting.category) == ("auto_routed", "network")
    assert waiting.review_items.get().state == "resolved"
    assert route_waiting(dry_run=False) == []


@pytest.mark.django_db
def test_a_dry_run_changes_nothing(waiting):
    flag_on()

    assert route_waiting(dry_run=True) == [(waiting.public_id, "network")]

    waiting.refresh_from_db()
    assert waiting.status == "pending_review"
    assert waiting.review_items.get().state == "pending"


@pytest.mark.django_db
def test_nothing_waiting_is_routed_while_auto_route_is_off(waiting):
    assert route_waiting(dry_run=False) == []


@pytest.mark.django_db
def test_a_claimed_owned_released_or_held_back_ticket_is_left_waiting(waiting, employee_user):
    flag_on()
    item = waiting.review_items.get()

    item.claim(employee_user)
    assert route_waiting(dry_run=False) == []
    waiting.review_items.update(state="pending")

    Ticket.objects.filter(pk=waiting.pk).update(assigned_to=employee_user)
    assert route_waiting(dry_run=False) == []
    Ticket.objects.filter(pk=waiting.pk).update(assigned_to=None)

    for branch in ("block", "auto_route", "escalate"):
        waiting.routing_decisions.update(branch=branch)
        assert route_waiting(dry_run=False) == []


@pytest.mark.django_db
def test_a_mask_failed_ticket_wins_over_its_agent_handoff_reason(
    employee_user, engine_proposes_a_route
):
    ticket = _handed_off(employee_user, "agent_needs_staff")
    Ticket.objects.filter(id=ticket.id).update(pii_level=PIILevel.MASK_FAILED.value)

    ticket_process(str(ticket.id))

    assert ticket.routing_decisions.get().reason_code == "pii_mask_failed"


@pytest.mark.django_db
def test_a_confirmed_handoff_below_the_route_bar_routes_with_the_reason(employee_user, monkeypatch):
    monkeypatch.setattr(Ticket, "store_embedding", lambda *a: None)
    monkeypatch.setattr(incidents, "classify", lambda *a: IncidentVerdict(kind="unique"))
    monkeypatch.setattr(
        ai_engine,
        "analyze",
        lambda masked, request_id, categories, runbooks=None: _route_response(
            request_id, rerank_top1=0.0
        ),
    )
    ticket = _handed_off(employee_user, "agent_unresolved")

    ticket_process(str(ticket.id))

    decision = ticket.routing_decisions.get()
    assert (decision.branch, decision.reason_code) == ("auto_route", "trust_below_route_threshold")


@pytest.mark.django_db
def test_a_confirmed_handoff_is_held_back_while_auto_route_is_off(
    employee_user, engine_proposes_a_route
):
    flags_off(FlagBranch.AUTO_ROUTE)
    ticket = _handed_off(employee_user, "agent_needs_staff", SUMMARY)

    ticket_process(str(ticket.id))

    ticket.refresh_from_db()
    assert ticket.routing_decisions.get().branch == "auto_route"
    assert ticket.status == "pending_review"
    assert list(ticket.review_items.values_list("queue", flat=True)) == ["low_confidence"]


@pytest.mark.django_db
def test_handoff_summary_never_reaches_triage_or_routing(employee_user, monkeypatch):
    sent: list[str] = []

    def analyze(masked, request_id, categories, runbooks=None):
        sent.append(masked.model_dump_json() + json.dumps([c.model_dump() for c in categories]))
        return _route_response(request_id)

    monkeypatch.setattr(Ticket, "store_embedding", lambda *a: None)
    monkeypatch.setattr(incidents, "classify", lambda *a: IncidentVerdict(kind="unique"))
    monkeypatch.setattr(ai_engine, "analyze", analyze)
    ticket = _handed_off(employee_user, "agent_needs_staff", SUMMARY)

    ticket_process(str(ticket.id))

    (request,) = sent
    assert SUMMARY not in request and "vol-db-01" not in request
    run = ticket.ai_runs.get()
    assert SUMMARY not in json.dumps(run.trust_signals)
    assert "proposed_handoff_summary" not in json.dumps(run.trust_signals)


# --- behaviour ------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["agent_needs_staff", "agent_unresolved"])
def test_a_confirmed_handoff_is_routed_to_the_owning_team(
    employee_user, engine_proposes_a_route, reason
):
    ticket = _handed_off(employee_user, reason, SUMMARY)

    ticket_process(str(ticket.id))

    ticket.refresh_from_db()
    decision = ticket.routing_decisions.get()
    assert (decision.branch, decision.reason_code) == ("auto_route", "all_checks_passed")
    assert (ticket.status, ticket.category) == ("auto_routed", "network")
    assert not ticket.review_items.exists()
    assert ticket.proposed_handoff_summary == SUMMARY


@pytest.mark.django_db
def test_a_ticket_cannot_carry_an_unknown_handoff_reason(employee_user):
    with pytest.raises(IntegrityError), transaction.atomic():
        _handed_off(employee_user, "agent_felt_like_it")
