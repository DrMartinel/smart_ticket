"""
A ticket the agent handed to a person (F15 BR-F15-14, FR-F15-017). One the person confirmed with
nothing gone wrong (`agent_needs_staff`, `agent_unresolved`) is routed like any ticket; every other
reason sends it to HITL with that reason, whatever ai-engine proposed (ADR-0060).
"""

import json

import pytest
from django.db import IntegrityError, transaction

from apps.incidents.services.incidents import incidents
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import IncidentVerdict, Ticket, TicketSource
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.services.pipeline import ticket_process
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
@pytest.mark.parametrize(
    "reason", ["agent_step_limit", "agent_tool_failed", "agent_mask_failed", "agent_guard_unmet"]
)
def test_a_failure_handoff_reaches_a_person_whatever_ai_engine_proposed(
    employee_user, engine_proposes_a_route, reason
):
    ticket = _handed_off(employee_user, reason)

    ticket_process(str(ticket.id))

    ticket.refresh_from_db()
    decision = ticket.routing_decisions.get()
    assert (decision.branch, decision.reason_code) == ("hitl", reason)
    assert ticket.status == "pending_review"
    assert list(ticket.review_items.values_list("queue", flat=True)) == ["low_confidence"]


@pytest.mark.django_db
def test_a_mask_failed_ticket_wins_over_its_agent_handoff_reason(
    employee_user, engine_proposes_a_route
):
    ticket = _handed_off(employee_user, "agent_needs_staff")
    Ticket.objects.filter(id=ticket.id).update(pii_level=PIILevel.MASK_FAILED.value)

    ticket_process(str(ticket.id))

    assert ticket.routing_decisions.get().reason_code == "pii_mask_failed"


@pytest.mark.django_db
def test_a_confirmed_handoff_below_the_route_bar_goes_to_a_person(employee_user, monkeypatch):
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
    assert (decision.branch, decision.reason_code) == ("hitl", "trust_below_route_threshold")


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
