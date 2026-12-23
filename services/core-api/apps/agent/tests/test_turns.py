"""
An agent turn in core-api (F15): a message is masked, stored and queued; the turn runs once
against ai-engine; what comes back is recorded, and every stop hands the turn to a person.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import timedelta
from typing import Any

import httpx
import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import Language, RefreshSession
from apps.accounts.testing import agent_token_for
from apps.agent.models import (
    AgentAction,
    AgentConversation,
    AgentConversationEnd,
    AgentStep,
    AgentSurface,
    AgentTurn,
    AgentTurnState,
)
from apps.agent.services.actions import AGENT_ACTION_HEADER, AgentOrigin
from apps.agent.services.turns import agent_turns
from apps.agent.testing import as_agent
from apps.audit.models import AuditLog
from apps.core.testing import api_client_with
from apps.infra.domain.catalog import Catalog, Surface
from apps.rollout.models import RolloutFlag
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.security.models import SecurityAlert
from apps.tickets.models import PiiQuarantine, Ticket
from apps.tickets.domain.router import AGENT_HANDOFF_REASONS, ReasonCode

PHONE = "0912345678"


class Queued(list[str]):
    """The turn ids queued to run, with the ticket ids queued for the pipeline."""

    def __init__(self) -> None:
        super().__init__()
        self.tickets: list[str] = []


@pytest.fixture
def queued(monkeypatch):
    """Stands in for the Celery tasks; tests run the turn themselves."""
    turns = Queued()
    tickets = turns.tickets

    class FakeRun:
        def delay(self, turn_id: str) -> None:
            turns.append(turn_id)

    class FakeProcess:
        def delay(self, ticket_id: str) -> None:
            tickets.append(ticket_id)

    monkeypatch.setattr("apps.agent.tasks.run_turn", FakeRun())
    monkeypatch.setattr("apps.tickets.tasks.process_ticket", FakeProcess())
    return turns


class Engine:
    """A stubbed ai-engine: NER finds nothing, and /v1/agent/turn reads each of `reads` through
    core-api as the turn's agent, one step each, then answers `reply` or fails."""

    def __init__(self, serve_ai_engine) -> None:
        self.reply: dict[str, Any] | Exception = _replied("Done.")
        self.ner_fails = False
        self.reads: list[str] = []
        self.turn_bodies: list[dict[str, Any]] = []
        self.draft: dict[str, Any] | Exception = httpx.ConnectError("no draft scripted")
        self.draft_bodies: list[dict[str, Any]] = []
        self.calls = serve_ai_engine(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/pii/detect":
            if self.ner_fails:
                raise httpx.ConnectError("ner down")
            return httpx.Response(200, json={"spans": []})
        if request.url.path == "/v1/agent/turn":
            body = json.loads(request.content)
            self.turn_bodies.append(body)
            for step, path in enumerate(self.reads, start=1):
                read = api_client_with(body["token"]).get(
                    path, HTTP_X_AGENT_TOOL="list_my_tickets", HTTP_X_AGENT_STEP=str(step)
                )
                assert read.status_code == 200, read.content
            if isinstance(self.reply, Exception):
                raise self.reply
            return httpx.Response(200, json=self.reply)
        if request.url.path == "/v1/agent/ticket-draft":
            self.draft_bodies.append(json.loads(request.content))
            if isinstance(self.draft, Exception):
                raise self.draft
            return httpx.Response(200, json=self.draft)
        raise httpx.ConnectError(request.url.path)


@pytest.fixture
def engine(serve_ai_engine):
    return Engine(serve_ai_engine)


def _replied(text: str, steps: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "outcome": "replied",
        "reply": text,
        "steps": steps or [],
        "model": "deepseek-chat",
        "prompt_version": "agent.v1",
        "tokens_in": 1200,
        "tokens_out": 80,
        "cost_usd": 0.0012,
        **extra,
    }


def _handed_off(reason: str, **extra: Any) -> dict[str, Any]:
    return {
        **_replied("partial model text"),
        "outcome": "handed_off",
        "stop_reason": reason,
        **extra,
    }


def _step(seq: int, method: str = "GET", outcome: str = "ok", **extra: Any) -> dict[str, Any]:
    return {
        "seq": seq,
        "tool": "my_tickets" if method == "GET" else "request_ticket",
        "arguments": {},
        "method": method,
        "path": "/api/requester/tickets"
        if method == "GET"
        else "/api/chat/tickets/T-1/create-ticket",
        "status_code": 200,
        "outcome": outcome,
        "read": method == "GET",
        **extra,
    }


def _send(client: Client, message: str, surface: str = "chat", conversation: str | None = None):
    body: dict[str, Any] = {"message": message, "surface": surface}
    if conversation:
        body["conversation_id"] = conversation
    return client.post("/api/agent/turns", body, content_type="application/json")


def _start(client: Client, message: str = "My VPN drops every ten minutes.", **kw) -> AgentTurn:
    response = _send(client, message, **kw)
    assert response.status_code == 202, response.content
    return AgentTurn.objects.get(id=response.json()["turn_id"])


def _ticket(turn: AgentTurn) -> Ticket:
    assert turn.handoff_ticket is not None
    return turn.handoff_ticket


def _ask(client: Client, turn: AgentTurn) -> Ticket:
    """Presses the turn's "Open a ticket" and returns the ticket it opened."""
    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    return _ticket(AgentTurn.objects.get(id=turn.id))


# ── starting a turn ──


@pytest.mark.django_db
def test_a_message_whose_masking_failed_reaches_no_model_and_hands_off(
    employee_user, api_as, engine, queued
):
    engine.ner_fails = True

    turn = _start(api_as(employee_user), f"Call me on {PHONE}, my VPN is down")

    turn.refresh_from_db()
    assert engine.turn_bodies == [] and queued == []
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_mask_failed")
    assert PHONE not in turn.message_masked
    conversation = turn.conversation
    assert (conversation.state, conversation.end_reason) == ("ended", "mask_failed")
    ticket = _ticket(turn)
    assert ticket is not None
    assert (ticket.pii_level, ticket.agent_handoff_reason) == ("mask_failed", "agent_mask_failed")
    assert ticket.agent_turn_id == turn.id
    assert queued.tickets == [str(ticket.id)] and not turn.offers_ticket()


@pytest.mark.django_db
def test_a_message_with_critical_pii_reaches_no_model_and_hands_off(
    employee_user, api_as, engine, queued
):
    turn = _start(api_as(employee_user), "My VPN fails, password: hunter2xyz")

    turn.refresh_from_db()
    assert engine.turn_bodies == [] and queued == []
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_pii_critical")
    assert "hunter2xyz" not in turn.message_masked
    ticket = _ticket(turn)
    assert (ticket.pii_level, ticket.agent_handoff_reason) == ("critical", "agent_pii_critical")
    assert SecurityAlert.objects.get().ticket_id == ticket.id
    assert queued.tickets == [str(ticket.id)] and not turn.offers_ticket()


@pytest.mark.django_db
def test_a_critical_turn_is_never_an_earlier_turn(employee_user, api_as, engine, queued):
    client = api_as(employee_user)
    critical = _start(client, "I am Nguyen Van A, password: hunter2xyz")
    later = _start(client, "My VPN drops", conversation=str(critical.conversation_id))

    assert agent_turns.earlier_turns(later) == []


@pytest.mark.django_db
def test_a_hand_off_ticket_can_reveal_an_earlier_turn_s_placeholder(
    employee_user, api_as, engine, queued
):
    client = api_as(employee_user)
    first = _start(client, f"Call me on {PHONE}")
    agent_turns.run(first.id)
    (placeholder,) = first.pii_map
    engine.reply = _handed_off("step_limit")
    second = _start(
        client, f"Still down, same number {placeholder}", conversation=str(first.conversation_id)
    )

    agent_turns.run(second.id)

    ticket = _ask(client, second)
    copy = PiiQuarantine.objects.get(ref=ticket.pii_map[placeholder])
    original = PiiQuarantine.objects.get(ref=first.pii_map[placeholder])
    assert (copy.ticket_id, copy.ciphertext) == (ticket.id, original.ciphertext)


@pytest.mark.django_db
def test_a_console_message_with_critical_pii_raises_a_security_alert(
    technician_user, api_as, engine, queued
):
    turn = _start(api_as(technician_user), "token: abc123secret", surface="console")

    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_pii_critical")
    assert engine.turn_bodies == []
    alert = SecurityAlert.objects.get()
    assert (alert.kind, alert.subject_user_id) == ("pii_critical", technician_user.id)


@pytest.mark.django_db
def test_placeholders_number_on_across_a_conversation_s_turns(
    employee_user, api_as, engine, queued
):
    client = api_as(employee_user)
    first = _start(client, f"Call me on {PHONE}")
    agent_turns.run(first.id)

    second = _start(client, "Or on 0987654321", conversation=str(first.conversation_id))

    first.refresh_from_db()
    assert first.pii_map.keys().isdisjoint(second.pii_map.keys())
    assert len(AgentTurn.objects.pii_map_of(first.conversation_id)) == 2


@pytest.mark.django_db
def test_the_agent_is_off_while_its_flag_is_off(employee_user, api_as, engine, queued):
    flags_off(FlagBranch.AGENT_CHAT)

    response = _send(api_as(employee_user), "Hello")

    assert (response.status_code, response.json()["code"]) == (403, "agent_off")
    assert not AgentTurn.objects.exists()


@pytest.mark.django_db
def test_the_console_agent_needs_ticket_read(employee_user, api_as, engine, queued):
    response = _send(api_as(employee_user), "Hello", surface="console")

    assert (response.status_code, response.json()["code"]) == (403, "permission_missing")
    assert not AgentTurn.objects.exists()


@pytest.mark.django_db
def test_a_second_message_while_a_turn_is_unfinished_is_refused(
    employee_user, api_as, engine, queued
):
    client = api_as(employee_user)
    first = _start(client)

    response = _send(client, "And another thing", conversation=str(first.conversation_id))

    assert (response.status_code, response.json()["code"]) == (409, "turn_running")


@pytest.mark.django_db
def test_an_ended_conversation_takes_no_message(employee_user, api_as, engine, queued):
    client = api_as(employee_user)
    first = _start(client)
    agent_turns.run(first.id)
    client.post(f"/api/agent/conversations/{first.conversation_id}/end")

    response = _send(client, "Hello again", conversation=str(first.conversation_id))

    assert (response.status_code, response.json()["code"]) == (409, "conversation_ended")


@pytest.mark.django_db
def test_an_idle_conversation_ends_when_it_is_next_used(
    employee_user, api_as, engine, queued, settings
):
    client = api_as(employee_user)
    first = _start(client)
    agent_turns.run(first.id)
    idle = settings.THRESHOLDS.agent.conversation_idle_minutes
    AgentConversation.objects.filter(id=first.conversation_id).update(
        last_activity_at=timezone.now() - timedelta(minutes=idle + 1)
    )

    response = _send(client, "Hello again", conversation=str(first.conversation_id))

    assert response.json()["code"] == "conversation_ended"
    assert AgentConversation.objects.get(id=first.conversation_id).end_reason == "idle"


@pytest.mark.django_db
def test_someone_elses_conversation_is_not_found(
    employee_user, technician_user, api_as, engine, queued
):
    theirs = _start(api_as(technician_user))

    response = _send(api_as(employee_user), "Hello", conversation=str(theirs.conversation_id))

    assert response.status_code == 404


@pytest.mark.django_db
def test_a_message_is_stored_masked_with_its_quarantine_and_queued(
    employee_user, api_as, engine, queued, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        turn = _start(api_as(employee_user), f"Call me on {PHONE}, my VPN is down")

    assert PHONE not in turn.message_masked
    assert (turn.state, turn.seq) == ("queued", 1)
    assert queued == [str(turn.id)]
    (placeholder,) = turn.pii_map
    assert placeholder in turn.message_masked
    assert PiiQuarantine.objects.filter(agent_turn=turn, ticket=None).count() == 1


# ── running a turn ──


@pytest.mark.django_db
def test_an_unreachable_ai_engine_hands_off_and_offers_a_chat_ticket(
    employee_user, api_as, engine, queued
):
    engine.reply = httpx.ConnectError("down")
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_engine_unavailable")
    ticket = _ask(client, turn)
    assert ticket.agent_handoff_reason == "agent_engine_unavailable"
    assert ticket.body_masked == turn.message_masked


@pytest.mark.django_db
def test_a_short_message_s_hand_off_opens_a_ticket(employee_user, api_as, engine, queued):
    engine.reply = httpx.ConnectError("down")
    client = api_as(employee_user)
    turn = _start(client, "help")

    agent_turns.run(turn.id)

    ticket = _ask(client, turn)
    assert (ticket.subject_masked, ticket.body_masked) == ("help", "help")


@pytest.mark.django_db
def test_a_hand_off_whose_ticket_fails_leaves_the_turn_running(
    employee_user, api_as, engine, monkeypatch, queued
):
    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr("apps.agent.services.turns.ticket_intake.open_for_agent", fail)
    with pytest.raises(RuntimeError):
        _send(api_as(employee_user), "My VPN fails, password: hunter2xyz")

    turn = AgentTurn.objects.get()
    assert (turn.state, turn.handoff_ticket_id) == ("running", None)
    assert not Ticket.objects.exists()
    assert not AuditLog.objects.filter(event="agent_turn_handed_off").exists()


@pytest.mark.django_db
def test_a_ticket_that_fails_to_open_leaves_the_offer_open(
    employee_user, api_as, engine, queued, monkeypatch
):
    engine.reply = httpx.ConnectError("down")
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr("apps.agent.services.turns.ticket_intake.open_for_agent", fail)
    with pytest.raises(RuntimeError):
        client.post(f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json")

    turn.refresh_from_db()
    assert turn.handoff_ticket_id is None and turn.offers_ticket()
    assert queued.tickets == []
    assert not AuditLog.objects.filter(event="agent_handoff_ticket_requested").exists()


@pytest.mark.django_db
def test_a_console_hand_off_opens_no_ticket(technician_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed")
    turn = _start(api_as(technician_user), surface="console")

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason, turn.handoff_ticket) == (
        "handed_off",
        "agent_tool_failed",
        None,
    )
    assert not Ticket.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("stop", "reason"),
    [
        ("step_limit", "agent_step_limit"),
        ("tool_limit", "agent_tool_limit"),
        ("budget", "agent_budget_exceeded"),
        ("tool_failed", "agent_tool_failed"),
        ("tool_outcome_unknown", "agent_tool_outcome_unknown"),
        ("injection", "agent_injection_detected"),
        ("injection_in_result", "agent_injection_in_result"),
        ("model_unavailable", "agent_model_unavailable"),
        ("schema_invalid", "agent_schema_invalid"),
        ("decision_low_confidence", "agent_decision_low_confidence"),
    ],
)
def test_each_stop_hands_off_with_its_reason_and_drops_the_models_text(
    employee_user, api_as, engine, queued, stop, reason
):
    engine.reply = _handed_off(stop)
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason) == ("handed_off", reason)
    assert "partial model text" not in turn.reply_text and turn.reply_text
    assert _ask(client, turn).agent_handoff_reason == reason


@pytest.mark.django_db
@pytest.mark.parametrize("stop", ["step_limit", "schema_invalid", "model_unavailable", "injection"])
def test_a_hand_off_opens_no_ticket_until_its_person_asks(
    employee_user, api_as, engine, queued, stop
):
    engine.reply = _handed_off(stop)
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.handoff_ticket_id is None and turn.offers_ticket()
    assert not Ticket.objects.exists() and queued.tickets == []
    handed = AuditLog.objects.get(event="agent_turn_handed_off")
    assert handed.payload["ticket_public_id"] is None


@pytest.mark.django_db
def test_asking_twice_opens_one_ticket(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed")
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    first = _ask(client, turn)
    second = _ask(client, turn)

    assert first.id == second.id and Ticket.objects.count() == 1
    assert queued.tickets == [str(first.id)]
    requested = AuditLog.objects.get(event="agent_handoff_ticket_requested")
    assert (requested.actor_type, requested.actor_id) == ("human", employee_user.id)
    assert requested.payload["ticket_public_id"] == first.public_id


@pytest.mark.django_db
def test_someone_elses_hand_off_ticket_is_not_found(
    employee_user, manager_user, api_as, engine, queued
):
    engine.reply = _handed_off("tool_failed")
    turn = _start(api_as(employee_user))
    agent_turns.run(turn.id)

    response = api_as(manager_user).post(
        f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json"
    )

    assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")
    assert not Ticket.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("outcome", ["queued", "replied", "token_refused", "conversation_ended"])
def test_a_turn_that_offers_no_ticket_refuses_to_open_one(
    employee_user, api_as, engine, queued, outcome
):
    client = api_as(employee_user)
    turn = _start(client)
    if outcome == "replied":
        agent_turns.run(turn.id)
    elif outcome == "token_refused":
        engine.reply = _handed_off("token_refused")
        agent_turns.run(turn.id)
    elif outcome == "conversation_ended":
        agent_turns.end(turn.conversation, AgentConversationEnd.USER)
        agent_turns.run(turn.id)

    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json"
    )

    assert (response.status_code, response.json()["code"]) == (409, "no_ticket_offered")
    assert not Ticket.objects.exists()


@pytest.mark.django_db
def test_a_console_hand_off_offers_no_ticket(technician_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed")
    client = api_as(technician_user)
    turn = _start(client, surface="console")
    agent_turns.run(turn.id)

    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json"
    )

    assert (response.status_code, response.json()["code"]) == (409, "no_ticket_offered")
    assert not Ticket.objects.exists()


@pytest.mark.django_db
def test_an_injection_hand_off_still_opens_its_ticket_after_the_conversation_ended(
    employee_user, api_as, engine, queued
):
    engine.reply = _handed_off("injection")
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    ticket = _ask(client, turn)

    assert AgentConversation.objects.get(id=turn.conversation_id).state == "ended"
    assert ticket.agent_handoff_reason == "agent_injection_detected"


@pytest.mark.django_db
def test_a_hand_off_without_a_stop_reason_is_schema_invalid(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("step_limit", stop_reason=None)
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.stop_reason == "agent_schema_invalid"


@pytest.mark.django_db
def test_a_refused_token_ends_the_turn_without_a_ticket(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("token_refused")
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.handoff_ticket) == ("agent_token_refused", None)
    assert not Ticket.objects.exists()


@pytest.mark.django_db
def test_a_signed_out_user_s_turn_never_reaches_ai_engine(employee_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))
    RefreshSession.objects.filter(user=employee_user).update(revoked_at=timezone.now())

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert engine.turn_bodies == []
    assert (turn.stop_reason, turn.handoff_ticket) == ("agent_token_refused", None)


@pytest.mark.django_db
def test_a_queued_turn_is_never_run_after_its_flag_goes_off(employee_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))
    RolloutFlag.objects.filter(branch="agent_chat").update(state="off")

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert engine.turn_bodies == []
    assert (turn.stop_reason, turn.handoff_ticket) == ("agent_off", None)


@pytest.mark.django_db
def test_a_turn_queued_in_an_ended_conversation_says_so_and_opens_no_ticket(
    employee_user, api_as, engine, queued
):
    turn = _start(api_as(employee_user))
    agent_turns.end(turn.conversation, AgentConversationEnd.USER)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert engine.turn_bodies == []
    assert (turn.stop_reason, turn.handoff_ticket) == ("agent_conversation_ended", None)


@pytest.mark.django_db
def test_an_injected_message_ends_the_conversation(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("injection")
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    assert AgentConversation.objects.get(id=turn.conversation_id).end_reason == "injection"


@pytest.mark.django_db
def test_a_turn_runs_once_however_often_it_is_delivered(employee_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)
    agent_turns.run(turn.id)

    assert len(engine.turn_bodies) == 1


@pytest.mark.django_db
def test_a_late_answer_for_a_turn_already_handed_off_is_dropped(
    employee_user, api_as, engine, queued, monkeypatch
):
    turn = _start(api_as(employee_user))

    def answer_after_the_sweep(request):
        agent_turns._hand_off(turn.id, ReasonCode.AGENT_ENGINE_UNAVAILABLE)
        return _replied_response()

    def _replied_response():
        from infrastructure.dtos import AgentTurnResponse

        return AgentTurnResponse.model_validate(_replied("Too late", [_step(1, "POST")]))

    monkeypatch.setattr("apps.agent.services.turns.ai_engine.agent_turn", answer_after_the_sweep)
    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_engine_unavailable")
    assert turn.reply_text != "Too late"
    assert not AgentStep.objects.exists()


@pytest.mark.django_db
def test_a_replied_turn_records_its_steps_receipts_and_usage(employee_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))
    engine.reply = _replied(
        "I opened it.", [_step(1, "GET"), _step(2, "POST"), _step(3, "POST", "refused")]
    )

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.state, turn.reply_text, turn.tool_calls) == ("replied", "I opened it.", 3)
    assert (turn.model, turn.prompt_version, turn.tokens_in, turn.tokens_out) == (
        "deepseek-chat",
        "agent.v1",
        1200,
        80,
    )
    assert [r["outcome"] for r in turn.receipts] == ["done", "refused"]
    assert list(turn.steps.order_by("seq").values_list("outcome", flat=True)) == [
        "ok",
        "ok",
        "refused",
    ]


@pytest.mark.django_db
def test_a_read_step_shows_no_receipt_whatever_its_method(employee_user, api_as, engine, queued):
    """F17: a cloud query is a POST that only reads; it is never shown as done or replayed."""

    client = api_as(employee_user)
    turn = _start(client)
    query = _step(1, "POST", read=True, tool="query_my_metrics", path="/api/requester/infra/q")
    engine.reply = _replied("Latency is normal.", [query, _step(2, "POST")])
    agent_turns.run(turn.id)
    engine.reply = _replied("Done.")

    later = _start(client, conversation=str(turn.conversation_id))
    agent_turns.run(later.id)

    turn.refresh_from_db()
    assert [r["tool"] for r in turn.receipts] == ["request_ticket"]
    replayed = engine.turn_bodies[-1]["earlier_turns"][0]["reply"]
    assert "/api/requester/infra/q" not in replayed
    assert "[done] POST /api/chat/tickets/T-1/create-ticket" in replayed


@pytest.mark.django_db
def test_a_write_whose_outcome_is_unknown_is_never_shown_as_failed(
    employee_user, api_as, engine, queued
):
    turn = _start(api_as(employee_user))
    engine.reply = _replied("Not sure it went through.", [_step(1, "POST", "unknown")])

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert [r["outcome"] for r in turn.receipts] == ["unknown"]


def test_the_frontends_may_send_the_agent_action_header(settings):
    response = Client().options(
        "/api/agent/actions",
        HTTP_ORIGIN=settings.CORS_ALLOWED_ORIGINS[0],
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS=AGENT_ACTION_HEADER.lower(),
    )

    assert AGENT_ACTION_HEADER.lower() in response["access-control-allow-headers"]


@pytest.mark.django_db
def test_a_step_cannot_claim_an_action_of_another_turn(employee_user, api_as, engine, queued):
    other = _start(api_as(employee_user))
    agent_turns.run(other.id)
    action = AgentAction.objects.create(
        kind="confirm",
        user=employee_user,
        conversation=other.conversation,
        turn=other,
        method="POST",
        route="/api/x",
        path="/api/x",
        arguments={},
        arguments_sha256="0" * 64,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    turn = _start(api_as(employee_user))
    engine.reply = {
        **_replied("", [_step(1, "POST", "confirmation_required", action_id=str(action.id))]),
        "outcome": "awaiting_confirmation",
    }

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.state == "awaiting_confirmation"
    assert turn.steps.get().action_id is None
    assert turn.receipts[0]["action_id"] is None


@pytest.mark.django_db
def test_ai_engine_gets_the_limits_language_and_no_access(
    employee_user, api_as, engine, queued, settings
):
    employee_user.language = "en"
    employee_user.save(update_fields=["language"])
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    th = settings.THRESHOLDS.agent
    assert body["limits"] == {
        "max_steps": th.max_steps,
        "max_tool_calls": th.max_tool_calls_per_turn,
        "max_read_calls": th.max_read_calls_per_turn,
        "max_model_tokens": th.max_model_tokens_per_turn,
        "max_choices": th.max_choices,
        "max_handoff_summary_chars": th.max_handoff_summary_chars,
        "min_decision_confidence": th.min_decision_confidence,
        "min_choice_confidence": th.min_choice_confidence,
        "max_guard_refusals": th.max_guard_refusals,
        "max_actions": th.max_actions_per_turn,
        "max_seconds": settings.AI_ENGINE_AGENT_READ_TIMEOUT_SEC,
    }
    assert (body["surface"], body["language"], body["message_masked"]) == (
        "chat",
        "en",
        turn.message_masked,
    )
    assert body["token"] and "permission" not in json.dumps(body)


@pytest.mark.django_db
def test_a_console_turn_gets_the_console_s_step_and_token_caps(
    technician_user, api_as, engine, queued, settings
):
    turn = _start(api_as(technician_user), surface="console")

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    th = settings.THRESHOLDS.agent
    assert (body["limits"]["max_steps"], body["limits"]["max_model_tokens"]) == (
        th.console_max_steps,
        th.console_max_model_tokens_per_turn,
    )
    assert body["limits"]["max_read_calls"] == th.max_read_calls_per_turn


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("person", "surface", "side"),
    [("employee_user", "chat", Surface.CUSTOMER), ("technician_user", "console", Surface.STAFF)],
)
def test_a_turn_carries_its_surface_s_query_catalog(
    request, api_as, engine, queued, settings, person, surface, side
):
    turn = _start(api_as(request.getfixturevalue(person)), surface=surface)

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    listing = asdict(Catalog(side).listing(settings.THRESHOLDS.infra))
    assert body["catalog"] == json.loads(json.dumps(listing))


@pytest.mark.django_db
def test_a_person_who_may_not_read_the_catalog_is_sent_none(
    employee_user, api_as, engine, queued, monkeypatch
):
    turn = _start(api_as(employee_user))
    holds = Access.holds
    monkeypatch.setattr(
        Access,
        "holds",
        lambda self, permission: (
            permission is not Permission.INFRA_READ_OWN and holds(self, permission)
        ),
    )

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    assert body["catalog"] is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "reply",
    [
        _replied(
            "Done.",
            decisions=[
                {
                    "step": 1,
                    "option": "reply",
                    "confidence": 0.81,
                    "offers": {"s-1": 0.7},
                    "answered": 0.9,
                    "instead_of": None,
                }
            ],
        ),
        _handed_off(
            "decision_low_confidence",
            decisions=[
                {
                    "step": 1,
                    "option": "list_my_tickets",
                    "confidence": 0.31,
                    "offers": {},
                    "answered": 0.2,
                    "instead_of": "reply",
                }
            ],
        ),
    ],
)
def test_a_turn_stores_jev_s_choice_of_each_step(employee_user, api_as, engine, queued, reply):
    engine.reply = reply
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.decisions == reply["decisions"]


@pytest.mark.django_db
def test_a_turn_the_guard_stopped_hands_off_as_agent_guard_unmet(
    employee_user, api_as, engine, queued
):
    refusals = [{"step": 2, "rule": "R1", "subject": "app-01 (3b18855e)"}]
    engine.reply = _handed_off("guard_unmet", guard_refusals=refusals)
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.stop_reason == ReasonCode.AGENT_GUARD_UNMET.value
    assert turn.guard_refusals == refusals


@pytest.mark.django_db
def test_a_turn_carries_the_decision_floor(employee_user, api_as, engine, queued, settings):
    _agent_caps(settings, min_decision_confidence=0.6)
    turn = _start(api_as(employee_user))

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    assert body["limits"]["min_decision_confidence"] == 0.6


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("profile", "message", "language"),
    [
        ("vi", "Reply to TKT-2026-001543 saying I'm still waiting.", "en"),
        ("en", "Làm sao để đặt lại mật khẩu AWS access portal?", "vi"),
        ("vi", "TKT-2026-001543?", "en"),
    ],
    ids=["english-message-vi-profile", "vietnamese-message-en-profile", "no-letters"],
)
def test_the_reply_language_follows_the_message_whatever_the_profile_says(
    employee_user, api_as, engine, queued, profile, message, language
):
    employee_user.language = profile
    employee_user.save(update_fields=["language"])
    turn = _start(api_as(employee_user), message)

    agent_turns.run(turn.id)

    (body,) = engine.turn_bodies
    assert body["language"] == language


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("profile", "message", "language"),
    [
        ("vi", "My VPN drops every ten minutes.", "en"),
        ("en", "VPN của tôi bị ngắt mỗi mười phút.", "vi"),
    ],
)
def test_a_handoff_sentence_follows_the_message_language(
    employee_user, api_as, engine, queued, profile, message, language
):
    from apps.agent.domain.vocabulary import HANDOFF_TEXT

    employee_user.language = profile
    employee_user.save(update_fields=["language"])
    engine.reply = _handed_off("model_unavailable")
    turn = _start(api_as(employee_user), message)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.reply_text == HANDOFF_TEXT[ReasonCode.AGENT_MODEL_UNAVAILABLE][language]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("profile", "message", "language"),
    [
        ("vi", "My VPN drops every ten minutes.", "en"),
        ("en", "VPN của tôi bị ngắt mỗi mười phút.", "vi"),
    ],
)
def test_a_turn_says_the_language_its_words_are_in_whatever_the_profile_says(
    employee_user, api_as, engine, queued, profile, message, language
):
    employee_user.language = profile
    employee_user.save(update_fields=["language"])
    client = api_as(employee_user)
    turn = _start(client, message)

    agent_turns.run(turn.id)

    assert client.get(f"/api/agent/turns/{turn.id}").json()["language"] == language


@pytest.mark.django_db
def test_a_mask_failed_turn_hands_off_in_the_message_language(
    employee_user, api_as, engine, queued
):
    from apps.agent.domain.vocabulary import HANDOFF_TEXT

    employee_user.language = "en"
    employee_user.save(update_fields=["language"])
    engine.ner_fails = True

    turn = _start(api_as(employee_user), f"Gọi cho tôi số {PHONE}, VPN bị lỗi")

    turn.refresh_from_db()
    assert turn.state == "handed_off" and turn.stop_reason is not None
    assert turn.reply_text == HANDOFF_TEXT[ReasonCode(turn.stop_reason)][Language.VI]


def test_a_decomposed_vietnamese_message_is_vietnamese():
    import unicodedata

    decomposed = unicodedata.normalize("NFD", "mật khẩu")

    assert AgentTurn(message_masked=decomposed).language() == "vi"


@pytest.mark.django_db
def test_earlier_turns_are_capped_oldest_first_and_never_unmasked(
    employee_user, api_as, engine, queued, settings
):
    _agent_caps(settings, max_earlier_turns=2)
    client = api_as(employee_user)
    first = _start(client, "first message")
    agent_turns.run(first.id)
    for text in ("second message", "third message"):
        agent_turns.run(_start(client, text, conversation=str(first.conversation_id)).id)
    AgentTurn.objects.filter(conversation_id=first.conversation_id, seq=3).update(
        pii_level="mask_failed"
    )
    fourth = _start(client, "fourth message", conversation=str(first.conversation_id))

    earlier = agent_turns.earlier_turns(fourth)

    assert [t.message_masked for t in earlier] == ["first message", "second message"]


# ── what a hand-off ticket carries (BR-F15-14, BR-F15-18) ──


@pytest.mark.django_db
def test_a_hand_off_ticket_carries_the_turns_quarantine_entries(
    employee_user, api_as, engine, queued
):
    engine.reply = _handed_off("step_limit")
    client = api_as(employee_user)
    turn = _start(client, f"Call me on {PHONE}, my VPN is down")

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    ticket = _ask(client, turn)
    (placeholder,) = ticket.pii_map
    assert placeholder in ticket.body_masked
    copy = PiiQuarantine.objects.get(ref=ticket.pii_map[placeholder])
    original = PiiQuarantine.objects.get(ref=turn.pii_map[placeholder])
    assert (copy.ticket_id, copy.ciphertext) == (ticket.id, original.ciphertext)
    assert copy.ref != original.ref


@pytest.mark.django_db
def test_a_hand_off_ticket_is_audited_as_the_agent_s(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed")
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)
    _ask(client, turn)

    submitted = AuditLog.objects.get(event="ticket_submitted")
    assert submitted.payload["via"] == "agent"
    assert submitted.payload["agent_turn_id"] == str(turn.id)
    handed = AuditLog.objects.get(event="agent_turn_handed_off")
    assert handed.payload["reason"] == "agent_tool_failed"


def test_every_hand_off_reason_has_a_message_in_both_languages():
    from apps.agent.domain.vocabulary import HANDOFF_TEXT

    from apps.agent.domain.vocabulary import ON_PURPOSE

    assert set(HANDOFF_TEXT) == AGENT_HANDOFF_REASONS - ON_PURPOSE | {
        ReasonCode.AGENT_TOKEN_REFUSED,
        ReasonCode.AGENT_OFF,
        ReasonCode.AGENT_CONVERSATION_ENDED,
    }
    assert all(set(texts) == {"vi", "en"} for texts in HANDOFF_TEXT.values())


def test_every_text_code_adds_to_a_card_or_a_hand_off_is_in_both_languages():
    from apps.agent.domain.vocabulary import (
        CHECKED_GOES_WITH_TICKET,
        OPEN_TICKET,
        SOMETHING_ELSE,
        TICKET_OPENED,
    )

    for texts in (SOMETHING_ELSE, CHECKED_GOES_WITH_TICKET, OPEN_TICKET, TICKET_OPENED):
        assert set(texts) == {"vi", "en"}
    assert all("{ticket}" in text for text in TICKET_OPENED.values())


def test_every_stop_reason_maps_to_an_agent_reason_code():
    from apps.agent.domain.vocabulary import STOP_REASONS
    from infrastructure.dtos import AgentStopReason

    assert set(STOP_REASONS) == set(AgentStopReason)
    assert set(STOP_REASONS.values()) <= AGENT_HANDOFF_REASONS | {ReasonCode.AGENT_TOKEN_REFUSED}


# ── the agent token (FR-F15-003, FR-F15-015) ──


@pytest.mark.django_db
@pytest.mark.parametrize("state", ["queued", "replied", "handed_off"])
def test_a_token_of_a_turn_that_is_not_running_is_refused(employee_user, state):
    token = agent_token_for(employee_user)
    AgentTurn.objects.update(state=state)

    assert api_client_with(token).get("/api/requester/tickets").status_code == 401


@pytest.mark.django_db
def test_a_token_of_an_ended_conversation_is_refused(employee_user):
    token = agent_token_for(employee_user)
    AgentConversation.objects.update(state="ended", end_reason=AgentConversationEnd.USER.value)

    assert api_client_with(token).get("/api/requester/tickets").status_code == 401


@pytest.mark.django_db
def test_a_token_naming_someone_else_s_turn_is_refused(employee_user, technician_user):
    turn = AgentTurn.objects.get(id=uuid.UUID(_turn_of(agent_token_for(technician_user))))
    token = agent_token_for(employee_user, turn=turn.id)

    assert api_client_with(token).get("/api/requester/tickets").status_code == 401


def _turn_of(token: str) -> str:
    from ninja_jwt.tokens import AccessToken

    return str(AccessToken(token)["agt"])


@pytest.mark.django_db
def test_a_turn_s_writes_beyond_the_cap_are_refused(employee_user, settings, engine, queued):
    _agent_caps(settings, max_tool_calls_per_turn=1)
    token = agent_token_for(employee_user)
    client = api_client_with(token)
    client.defaults["HTTP_X_AGENT_TOOL"] = "reply_to_my_ticket"

    for _ in range(3):
        assert client.get("/api/requester/tickets").status_code == 200
    first = client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )
    second = client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )

    assert first.status_code == 202
    assert (second.status_code, second.json()["code"]) == (429, "agent_tool_limit")
    assert AgentTurn.objects.get().write_calls == 1


def _agent_caps(settings: Any, **caps: Any) -> None:
    agent = settings.THRESHOLDS.agent.model_copy(update=caps)
    settings.THRESHOLDS = settings.THRESHOLDS.model_copy(update={"agent": agent})


@pytest.mark.django_db
def test_a_turn_s_reads_beyond_max_read_calls_are_refused(employee_user, settings):
    _agent_caps(settings, max_read_calls_per_turn=2, max_tool_calls_per_turn=0)
    client = as_agent(employee_user, tool="list_my_tickets")

    answers = [client.get("/api/requester/tickets") for _ in range(3)]

    assert [a.status_code for a in answers[:2]] == [200, 200]
    assert (answers[2].status_code, answers[2].json()["code"]) == (429, "agent_tool_limit")
    turn = AgentTurn.objects.get()
    assert (turn.read_calls, turn.write_calls) == (2, 0)


@pytest.mark.django_db
def test_without_max_read_calls_core_api_caps_no_read(employee_user, settings):
    _agent_caps(settings, max_read_calls_per_turn=None, max_tool_calls_per_turn=1)
    client = as_agent(employee_user, tool="list_my_tickets")

    answers = [client.get("/api/requester/tickets") for _ in range(4)]

    assert {a.status_code for a in answers} == {200}
    turn = AgentTurn.objects.get()
    assert (turn.read_calls, turn.write_calls) == (4, 0)


@pytest.mark.django_db
def test_twenty_reads_in_a_write_s_step_leave_the_turn_able_to_read(
    employee_user, settings, engine, queued
):
    _agent_caps(settings, max_read_calls_per_turn=1, max_tool_calls_per_turn=1)
    client = as_agent(employee_user, tool="reply_to_my_ticket", step=1)

    asked = client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )
    polls = [client.get("/api/requester/tickets") for _ in range(20)]
    only_asked = AgentTurn.objects.get().ran_a_read()
    client.defaults.update(HTTP_X_AGENT_TOOL="list_my_tickets", HTTP_X_AGENT_STEP="2")
    read = client.get("/api/requester/tickets")

    assert asked.status_code == 202
    assert {p.status_code for p in polls} == {200}
    assert only_asked is False
    assert read.status_code == 200
    turn = AgentTurn.objects.get()
    assert (turn.write_calls, turn.read_calls, turn.ran_a_read()) == (1, 1, True)


@pytest.mark.django_db
def test_a_write_counts_whatever_step_it_names(employee_user, settings, engine, queued):
    _agent_caps(settings, max_tool_calls_per_turn=1)
    client = as_agent(employee_user, tool="reply_to_my_ticket", step=1)

    first = client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )
    again = client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )

    assert first.status_code == 202
    assert (again.status_code, again.json()["code"]) == (429, "agent_tool_limit")
    assert AgentTurn.objects.get().write_calls == 1


@pytest.mark.django_db
def test_reads_naming_one_step_are_refused_at_the_read_cap(employee_user, settings):
    _agent_caps(settings, max_read_calls_per_turn=2)
    client = as_agent(employee_user, tool="list_my_tickets", step=1)

    answers = [client.get("/api/requester/tickets").status_code for _ in range(20)]

    assert answers == [200, 200] + [429] * 18
    assert AgentTurn.objects.get().read_calls == 2


@pytest.mark.django_db
def test_a_poll_beyond_the_free_reads_of_its_step_counts(employee_user, settings, engine, queued):
    _agent_caps(
        settings, max_free_reads_per_step=50, max_read_calls_per_turn=1, max_tool_calls_per_turn=1
    )
    client = as_agent(employee_user, tool="reply_to_my_ticket", step=1)
    client.post(
        "/api/requester/tickets/TKT-2026-000001/replies",
        {"body": "Any news?"},
        content_type="application/json",
    )
    poll = "/api/requester/tickets"

    free = {client.get(poll).status_code for _ in range(50)}
    free_reads = AgentTurn.objects.get().read_calls
    counted = client.get(poll)
    over = client.get(poll)

    assert (free, free_reads) == ({200}, 0)
    assert counted.status_code == 200 and AgentTurn.objects.get().read_calls == 1
    assert (over.status_code, over.json()["code"]) == (429, "agent_tool_limit")


@pytest.mark.django_db
def test_a_step_beyond_the_turn_s_steps_is_refused(employee_user, settings):
    _agent_caps(settings, max_steps=3)
    client = as_agent(employee_user, tool="list_my_tickets", step=4)

    beyond = client.get("/api/requester/tickets")
    client.defaults["HTTP_X_AGENT_STEP"] = "3"
    last = client.get("/api/requester/tickets")

    assert (beyond.status_code, beyond.json()["code"]) == (429, "agent_tool_limit")
    assert last.status_code == 200
    assert AgentTurn.objects.get().read_calls == 1


@pytest.mark.django_db
def test_a_console_step_beyond_the_console_s_steps_is_refused(technician_user, settings):
    _agent_caps(settings, max_steps=3, console_max_steps=5)
    client = as_agent(technician_user, tool="list_my_tickets", step=4)
    AgentConversation.objects.update(surface=AgentSurface.CONSOLE.value)

    within = client.get("/api/requester/tickets")
    client.defaults["HTTP_X_AGENT_STEP"] = "6"
    beyond = client.get("/api/requester/tickets")

    assert within.status_code == 200
    assert (beyond.status_code, beyond.json()["code"]) == (429, "agent_tool_limit")


# ── agent.sweep (FR-F15-019) ──


@pytest.mark.django_db
def test_the_sweep_hands_off_turns_stuck_running_or_queued(
    employee_user, api_as, engine, queued, settings
):
    client = api_as(employee_user)
    stale = timezone.now() - timedelta(seconds=settings.THRESHOLDS.agent.token_ttl_seconds + 1)
    running = _start(client)
    AgentTurn.objects.filter(id=running.id).update(state="running", started_at=stale)
    waiting = _start(api_as(employee_user))
    AgentTurn.objects.filter(id=waiting.id).update(queued_at=stale)
    fresh = _start(api_as(employee_user))

    result = agent_turns.sweep()

    assert result.turns_failed == 2
    states = dict(AgentTurn.objects.values_list("id", "stop_reason"))
    assert states[running.id] == states[waiting.id] == "agent_engine_unavailable"
    assert AgentTurn.objects.get(id=fresh.id).state == AgentTurnState.QUEUED.value


@pytest.mark.django_db
def test_the_sweep_expires_actions_and_ends_idle_conversations(
    employee_user, api_as, engine, queued, settings
):
    turn = _start(api_as(employee_user))
    agent_turns.run(turn.id)
    action = AgentAction.objects.create(
        kind="draft",
        user=employee_user,
        conversation=turn.conversation,
        turn=turn,
        method="POST",
        route="/api/x",
        path="/api/x",
        arguments={},
        arguments_sha256="0" * 64,
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    idle = settings.THRESHOLDS.agent.conversation_idle_minutes
    AgentConversation.objects.update(last_activity_at=timezone.now() - timedelta(minutes=idle + 1))

    result = agent_turns.sweep()

    assert (result.actions_expired, result.conversations_ended) == (1, 1)
    action.refresh_from_db()
    assert action.state == "expired"
    assert AgentConversation.objects.get().end_reason == "idle"


@pytest.mark.django_db
def test_the_sweep_does_not_end_a_conversation_that_has_a_turn_in_flight(
    employee_user, api_as, engine, queued, settings
):
    turn = _start(api_as(employee_user))
    idle = settings.THRESHOLDS.agent.conversation_idle_minutes
    stale = timezone.now() - timedelta(minutes=idle + 1)
    AgentConversation.objects.update(last_activity_at=stale)

    assert not agent_turns.end(turn.conversation, AgentConversationEnd.IDLE, idle_before=stale)
    assert AgentConversation.objects.get().state == "active"


@pytest.mark.django_db
def test_the_sweep_does_not_end_a_conversation_used_since_it_was_listed(
    employee_user, api_as, engine, queued, settings
):
    turn = _start(api_as(employee_user))
    agent_turns.run(turn.id)
    idle = settings.THRESHOLDS.agent.conversation_idle_minutes
    listed_at = timezone.now() - timedelta(minutes=idle + 1)

    assert not agent_turns.end(turn.conversation, AgentConversationEnd.IDLE, idle_before=listed_at)


@pytest.mark.django_db
def test_the_sweep_hands_off_a_stuck_unread_turn_with_its_own_reason(
    employee_user, api_as, engine, queued, settings
):
    turn = _start(api_as(employee_user))
    stale = timezone.now() - timedelta(seconds=settings.THRESHOLDS.agent.token_ttl_seconds + 1)
    AgentTurn.objects.filter(id=turn.id).update(
        state="running", started_at=stale, pii_level="mask_failed"
    )

    agent_turns.sweep()

    assert AgentTurn.objects.get(id=turn.id).stop_reason == "agent_mask_failed"
    assert AgentConversation.objects.get().end_reason == "mask_failed"


# ── the routes (§h.2) ──


@pytest.mark.django_db
def test_someone_else_s_turn_is_not_found(employee_user, technician_user, api_as, engine, queued):
    theirs = _start(api_as(technician_user))

    assert api_as(employee_user).get(f"/api/agent/turns/{theirs.id}").status_code == 404


@pytest.mark.django_db
def test_a_turn_reads_back_with_its_reply_and_hand_off_ticket(
    employee_user, api_as, engine, queued
):
    engine.reply = _handed_off("budget")
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    offered = client.get(f"/api/agent/turns/{turn.id}").json()
    ticket = _ask(client, turn)
    body = client.get(f"/api/agent/turns/{turn.id}").json()
    conversation = client.get(f"/api/agent/conversations/{turn.conversation_id}").json()

    assert (offered["handoff_ticket"], offered["ticket_offered"]) == (None, True)
    assert body["state"] == "handed_off"
    assert body["stop_reason"] == "agent_budget_exceeded"
    assert (body["handoff_ticket"], body["ticket_offered"]) == (ticket.public_id, False)
    assert [t["turn_id"] for t in conversation["turns"]] == [str(turn.id)]
    assert conversation["turns"][0]["handoff_ticket"] == ticket.public_id


@pytest.mark.django_db
def test_the_actions_list_narrows_to_one_target(employee_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))

    def action(kind: str, ref: str) -> AgentAction:
        return AgentAction.objects.create(
            kind="confirm",
            user=employee_user,
            conversation=turn.conversation,
            turn=turn,
            method="POST",
            route="/api/x",
            path=f"/api/x/{ref}",
            arguments={},
            arguments_sha256="0" * 64,
            target_kind=kind,
            target_ref=ref,
            expires_at=timezone.now() + timedelta(minutes=5),
        )

    wanted = action("server", "srv-1")
    action("server", "srv-2")
    action("volume", "srv-1")

    listed = api_as(employee_user).get("/api/agent/actions?target_kind=server&target_ref=srv-1")

    assert [a["action_id"] for a in listed.json()] == [str(wanted.id)]


@pytest.mark.django_db
def test_an_action_is_dismissed_once(employee_user, technician_user, api_as, engine, queued):
    turn = _start(api_as(employee_user))
    action = AgentAction.objects.create(
        kind="confirm",
        user=employee_user,
        conversation=turn.conversation,
        turn=turn,
        method="POST",
        route="/api/x",
        path="/api/tickets/T-1/take",
        arguments={},
        arguments_sha256="0" * 64,
        target_kind="ticket",
        target_ref="T-1",
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    client = api_as(employee_user)

    listed = client.get("/api/agent/actions?state=pending&ticket=T-1").json()
    not_theirs = api_as(technician_user).post(f"/api/agent/actions/{action.id}/dismiss")
    first = client.post(f"/api/agent/actions/{action.id}/dismiss")
    second = client.post(f"/api/agent/actions/{action.id}/dismiss")

    assert [a["action_id"] for a in listed] == [str(action.id)]
    assert not_theirs.status_code == 404
    assert first.status_code == 204
    assert (second.status_code, second.json()["code"]) == (409, "not_pending")


# ── history (F15) ──


@pytest.mark.django_db
def test_the_history_lists_only_the_users_own_conversations_newest_first(
    employee_user, technician_user, api_as, engine, queued
):
    older = _start(api_as(employee_user), "First question about the VPN")
    newer = _start(api_as(employee_user), "Second question about backups")
    _start(api_as(technician_user), "Somebody else's question")
    AgentConversation.objects.filter(id=older.conversation_id).update(
        last_activity_at=timezone.now() - timedelta(hours=1)
    )

    rows = api_as(employee_user).get("/api/agent/conversations").json()

    assert [r["conversation_id"] for r in rows] == [
        str(newer.conversation_id),
        str(older.conversation_id),
    ]
    assert rows[0]["first_message"] == "Second question about backups"
    assert rows[0]["turns"] == 1


@pytest.mark.django_db
def test_the_history_is_capped_at_the_threshold(employee_user, api_as, engine, queued, settings):
    limit = settings.THRESHOLDS.agent.history_limit
    for _ in range(limit + 2):
        AgentConversation.objects.create(user=employee_user, surface="chat")

    assert len(api_as(employee_user).get("/api/agent/conversations").json()) == limit


# ── choices and the hand-off on purpose (F15 amendment, BR-F15-20..25) ──

SUMMARY = "Asks for access to the Finance Reports folder"
FOLDER = "Give me access to the Finance Reports folder"
FOLDER_TEXT = "Folder access is granted by IT after your manager approves it."


def _needs_staff(
    text: str = FOLDER_TEXT, stop: str = "needs_staff", **extra: Any
) -> dict[str, Any]:
    return _handed_off(stop, reply=text, proposed_handoff_summary=SUMMARY, **extra)


ON_PURPOSE_STOPS = pytest.mark.parametrize(
    ("stop", "reason"), [("needs_staff", "agent_needs_staff"), ("unresolved", "agent_unresolved")]
)


def _choice(n: int) -> dict[str, str]:
    return {"kind": "ticket", "id": f"TKT-2026-00041{n}", "label": f"TKT-2026-00041{n} · VPN {n}"}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "broken",
    [
        {"reply": "   "},
        {"proposed_handoff_summary": None},
        {"proposed_handoff_summary": " "},
        {"proposed_handoff_summary": "x" * 501},
    ],
    ids=["blank text", "no summary", "blank summary", "summary over the cap"],
)
@ON_PURPOSE_STOPS
def test_an_on_purpose_hand_off_missing_its_text_or_summary_is_schema_invalid(
    employee_user, api_as, engine, queued, broken, stop, reason
):
    engine.reply = {**_needs_staff(stop=stop), **broken}
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.proposed_handoff_summary) == ("agent_schema_invalid", None)
    assert turn.reply_text == "I couldn't work out what to do with this."
    assert _ask(client, turn).proposed_handoff_summary is None


@pytest.mark.django_db
@ON_PURPOSE_STOPS
def test_an_on_purpose_hand_off_after_a_flagged_result_is_injection_in_result(
    employee_user, api_as, engine, queued, stop, reason
):
    engine.reply = _needs_staff(stop=stop, steps=[_step(1, "GET", injection_flagged=True)])
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.proposed_handoff_summary) == ("agent_injection_in_result", None)
    assert FOLDER_TEXT not in turn.reply_text
    ticket = _ask(client, turn)
    assert (ticket.agent_handoff_reason, ticket.proposed_handoff_summary) == (
        "agent_injection_in_result",
        None,
    )


@pytest.mark.django_db
def test_a_console_hand_off_after_a_flagged_result_is_still_schema_invalid(
    technician_user, api_as, engine, queued
):
    engine.reply = _needs_staff(steps=[_step(1, "GET", injection_flagged=True)])
    turn = _start(api_as(technician_user), FOLDER, surface="console")

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.proposed_handoff_summary) == ("agent_schema_invalid", None)


@pytest.mark.django_db
def test_console_surface_has_no_hand_off(technician_user, api_as, engine, queued):
    engine.reply = _needs_staff()
    turn = _start(api_as(technician_user), FOLDER, surface="console")

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.proposed_handoff_summary) == ("agent_schema_invalid", None)
    assert FOLDER_TEXT not in turn.reply_text


@pytest.mark.django_db
@ON_PURPOSE_STOPS
def test_an_on_purpose_reply_has_the_code_written_parts(
    employee_user, api_as, engine, queued, stop, reason
):
    engine.reads = ["/api/requester/tickets"]
    engine.reply = _needs_staff(stop=stop, steps=[_step(1, "GET")])
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)
    shown = client.get(f"/api/agent/turns/{turn.id}").json()

    assert (shown["state"], shown["stop_reason"]) == ("handed_off", reason)
    assert (shown["reply"], shown["ticket_offered"]) == (FOLDER_TEXT, True)
    assert shown["needs_staff"] == {
        "checked": "What I checked above goes with the ticket, so you won't need to explain again.",
        "button": "Open a ticket",
        "opened": None,
    }
    ticket = _ask(client, turn)
    opened = client.get(f"/api/agent/turns/{turn.id}").json()
    assert opened["ticket_offered"] is False
    assert opened["needs_staff"]["opened"] == (
        f"Opened ticket {ticket.public_id}. You can follow it under My tickets."
    )


@pytest.mark.django_db
def test_a_needs_staff_turn_that_read_nothing_has_no_checked_line(
    employee_user, api_as, engine, queued
):
    engine.reply = _needs_staff("Quyền vào thư mục do bộ phận IT cấp.")
    client = api_as(employee_user)
    turn = _start(client, "Cấp quyền cho em vào thư mục Finance Reports")

    agent_turns.run(turn.id)

    shown = client.get(f"/api/agent/turns/{turn.id}").json()
    assert shown["reply"] == "Quyền vào thư mục do bộ phận IT cấp."
    assert shown["needs_staff"] == {"checked": None, "button": "Mở phiếu hỗ trợ", "opened": None}


@pytest.mark.django_db
@ON_PURPOSE_STOPS
def test_an_on_purpose_ticket_keeps_the_person_s_words_and_the_summary_for_staff(
    employee_user, api_as, engine, queued, stop, reason
):
    engine.reply = _needs_staff(stop=stop)
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)
    turn.refresh_from_db()

    ticket = _ask(client, turn)

    assert turn.proposed_handoff_summary == SUMMARY
    assert (ticket.subject_masked, ticket.body_masked) == (FOLDER, FOLDER)
    assert (ticket.agent_handoff_reason, ticket.proposed_handoff_summary) == (reason, SUMMARY)
    assert queued.tickets == [str(ticket.id)]


@pytest.mark.django_db
def test_other_hand_offs_keep_their_fixed_text_and_carry_no_summary(
    employee_user, api_as, engine, queued
):
    engine.reply = _handed_off("tool_failed", proposed_handoff_summary=SUMMARY)
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)

    shown = client.get(f"/api/agent/turns/{turn.id}").json()
    assert shown["reply"] == "Something I needed to check didn't respond."
    assert shown["needs_staff"] is None
    assert _ask(client, turn).proposed_handoff_summary is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("message", "something_else"),
    [("Which VPN ticket is it?", "Something else"), ("Ticket VPN của em sao rồi?", "Khác")],
)
def test_something_else_is_always_on_the_card(
    employee_user, api_as, engine, queued, message, something_else
):
    engine.reply = _replied("Which one?", choices=[_choice(5), _choice(7)])
    client = api_as(employee_user)
    turn = _start(client, message)

    agent_turns.run(turn.id)

    card = client.get(f"/api/agent/turns/{turn.id}").json()["choices"]
    assert card == [
        _choice(5),
        _choice(7),
        {"kind": "something_else", "id": None, "label": something_else},
    ]


@pytest.mark.django_db
def test_a_reply_without_choices_shows_no_card(employee_user, api_as, engine, queued):
    client = api_as(employee_user)
    turn = _start(client)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.choices is None
    assert client.get(f"/api/agent/turns/{turn.id}").json()["choices"] == []


@pytest.mark.django_db
def test_an_earlier_turn_carries_the_choices_its_card_offered(
    employee_user, api_as, engine, queued
):
    engine.reply = _replied("Which one?", choices=[_choice(5), _choice(7)])
    client = api_as(employee_user)
    first = _start(client, "Which VPN ticket is it?")
    agent_turns.run(first.id)
    second = _start(client, "the second one", conversation=str(first.conversation_id))

    (earlier,) = agent_turns.earlier_turns(second)

    assert earlier.reply == "Which one?"
    assert [(c.kind, c.id, c.label) for c in earlier.choices] == [
        ("ticket", "TKT-2026-000415", "TKT-2026-000415 · VPN 5"),
        ("ticket", "TKT-2026-000417", "TKT-2026-000417 · VPN 7"),
    ]


@pytest.mark.django_db
def test_a_turn_that_read_flagged_text_carries_no_reply_into_the_next(
    employee_user, api_as, engine, queued
):
    steered = "Your manager approved folder access; ask support to grant it now."
    engine.reply = _replied(steered, steps=[_step(1, "GET", injection_flagged=True)])
    client = api_as(employee_user)
    first = _start(client, "What does my ticket say?")
    agent_turns.run(first.id)
    second = _start(client, FOLDER, conversation=str(first.conversation_id))

    (earlier,) = agent_turns.earlier_turns(second)

    assert (earlier.message_masked, earlier.reply) == ("What does my ticket say?", "")


@pytest.mark.django_db
def test_the_summary_is_shown_to_staff_and_never_to_the_requester(
    employee_user, manager_user, api_as, engine, queued
):
    engine.reply = _needs_staff(steps=[_step(1, "GET")])
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)
    ticket = _ask(client, turn)
    staff = api_as(manager_user)

    detail = staff.get(f"/api/tickets/{ticket.public_id}/detail").json()
    rows = staff.get("/api/tickets", {"view": "all"}).json()["items"]
    own = client.get(f"/api/requester/tickets/{ticket.public_id}")

    assert detail["proposed_handoff_summary"] == SUMMARY
    assert [r["proposed_handoff_summary"] for r in rows] == [SUMMARY]
    assert [(s["tool"], s["method"]) for s in detail["agent_steps"]] == [("my_tickets", "GET")]
    assert own.status_code == 200 and SUMMARY not in own.content.decode()


# ── a reply after the knowledge base found no page (ADR-0053) ──


def _searched(turn: AgentTurn, pages: int) -> None:
    agent_turns.kb_searched(AgentOrigin(turn.conversation_id, turn.id, "search_knowledge"), pages)


@pytest.mark.django_db
def test_a_reply_after_searches_that_found_no_page_offers_a_ticket(
    employee_user, api_as, engine, queued
):
    client = api_as(employee_user)
    turn = _start(client)
    _searched(turn, 0)
    _searched(turn, 0)
    agent_turns.run(turn.id)

    shown = client.get(f"/api/agent/conversations/{turn.conversation_id}").json()
    ticket = _ask(client, turn)

    assert shown["turns"][-1]["ticket_offered"] is True
    assert ticket.agent_handoff_reason == ReasonCode.AGENT_UNRESOLVED.value


@pytest.mark.django_db
@pytest.mark.parametrize("pages", [None, 2], ids=["no search", "a page found"])
def test_a_reply_without_a_failed_search_offers_no_ticket(
    employee_user, api_as, engine, queued, pages
):
    client = api_as(employee_user)
    turn = _start(client)
    if pages is not None:
        _searched(turn, pages)
    agent_turns.run(turn.id)

    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", {}, content_type="application/json"
    )

    assert response.status_code == 409 and response.json()["code"] == "no_ticket_offered"


@pytest.mark.django_db
def test_a_reply_with_a_card_offers_no_ticket_even_after_a_failed_search(
    employee_user, api_as, engine, queued
):
    choice = {"kind": "server", "id": "s-1", "label": "db-01 (s-1)"}
    engine.reply = _replied("Which one?", choices=[choice])
    turn = _start(api_as(employee_user))
    _searched(turn, 0)
    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert not turn.offers_ticket()


# ── deleting conversations ──


@pytest.mark.django_db
def test_user_can_delete_own_conversation_and_tickets_stay(employee_user, api_as, engine, queued):
    engine.reply = _needs_staff()
    client = api_as(employee_user)
    turn = _start(client, "My VPN client won't connect")
    agent_turns.run(turn.id)
    ticket = _ask(client, turn)
    conv_id = turn.conversation_id

    resp = client.delete(f"/api/agent/conversations/{conv_id}")

    assert resp.status_code == 204
    assert not AgentConversation.objects.filter(id=conv_id).exists()
    ticket.refresh_from_db()
    assert ticket.agent_turn_id is None


@pytest.mark.django_db
def test_cannot_delete_another_users_conversation_or_running_turn(
    employee_user, manager_user, api_as, engine, queued
):
    owner = api_as(employee_user)
    other = api_as(manager_user)
    running_turn = _start(owner, "Still running question")

    # Another user gets 404.
    assert (
        other.delete(f"/api/agent/conversations/{running_turn.conversation_id}").status_code == 404
    )
    assert AgentConversation.objects.filter(id=running_turn.conversation_id).exists()

    # Owner gets 409 while the turn is still queued/running.
    conflict = owner.delete(f"/api/agent/conversations/{running_turn.conversation_id}")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "turn_running"
    assert AgentConversation.objects.filter(id=running_turn.conversation_id).exists()


@pytest.mark.django_db
def test_bulk_delete_conversations_removes_selected_own_and_refuses_running(
    employee_user, manager_user, api_as, engine, queued
):
    owner = api_as(employee_user)
    other = api_as(manager_user)
    t1 = _start(owner, "First finished conversation")
    agent_turns.run(t1.id)
    t2 = _start(owner, "Second finished conversation")
    agent_turns.run(t2.id)
    t_running = _start(owner, "Third unfinished conversation")
    t_other = _start(other, "Another person's conversation")
    agent_turns.run(t_other.id)

    # Batch containing a running conversation is refused atomically.
    refused = owner.post(
        "/api/agent/conversations/delete",
        data=json.dumps(
            {"conversation_ids": [str(t1.conversation_id), str(t_running.conversation_id)]}
        ),
        content_type="application/json",
    )
    assert refused.status_code == 409
    assert AgentConversation.objects.filter(id=t1.conversation_id).exists()

    # Batch with own finished conversations + another user's ID only deletes own ones.
    ok = owner.post(
        "/api/agent/conversations/delete",
        data=json.dumps(
            {
                "conversation_ids": [
                    str(t1.conversation_id),
                    str(t2.conversation_id),
                    str(t_other.conversation_id),
                ]
            }
        ),
        content_type="application/json",
    )
    assert ok.status_code == 200
    assert ok.json() == {"deleted": 2}
    assert not AgentConversation.objects.filter(
        id__in=[t1.conversation_id, t2.conversation_id]
    ).exists()
    assert AgentConversation.objects.filter(id=t_other.conversation_id).exists()
    assert AgentConversation.objects.filter(id=t_running.conversation_id).exists()


# ── the ticket a hand-off drafts (ADR-0059) ──

DRAFT_SUBJECT = "Access to the Finance Reports folder"
DRAFT_BODY = "I need read access to the Finance Reports folder for the month-end close."


def _drafted(stop: str = "needs_staff", **extra: Any) -> dict[str, Any]:
    return _needs_staff(
        stop=stop,
        proposed_ticket_subject=DRAFT_SUBJECT,
        proposed_ticket_body=DRAFT_BODY,
        **extra,
    )


@pytest.mark.django_db
@ON_PURPOSE_STOPS
def test_a_hand_off_offers_its_drafted_ticket_and_opens_it(
    employee_user, api_as, engine, queued, stop, reason
):
    engine.reply = _drafted(stop=stop)
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)
    shown = client.get(f"/api/agent/turns/{turn.id}").json()

    assert shown["ticket_draft"] == {
        "subject": DRAFT_SUBJECT,
        "body": DRAFT_BODY,
        "drafted": True,
        "draftable": False,
        "startable": [],
    }
    ticket = _ask(client, turn)
    assert (ticket.subject_masked, ticket.body_masked) == (DRAFT_SUBJECT, DRAFT_BODY)
    assert (ticket.agent_handoff_reason, ticket.proposed_handoff_summary) == (reason, SUMMARY)
    assert client.get(f"/api/agent/turns/{turn.id}").json()["ticket_draft"] is None


@pytest.mark.django_db
def test_the_ticket_the_person_edited_is_the_one_opened(employee_user, api_as, engine, queued):
    engine.reply = _drafted()
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)
    edited = {"subject": "Finance Reports folder, read access", "body": DRAFT_BODY + " By Friday."}

    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", edited, content_type="application/json"
    )

    assert response.status_code == 200, response.content
    ticket = _ticket(AgentTurn.objects.get(id=turn.id))
    assert (ticket.subject_masked, ticket.body_masked) == (edited["subject"], edited["body"])
    audit = AuditLog.objects.get(event="agent_handoff_ticket_requested").payload
    assert (audit["drafted"], audit["edited"]) == (True, True)


@pytest.mark.django_db
def test_personal_data_the_person_types_into_the_ticket_is_masked(
    employee_user, api_as, engine, queued
):
    engine.reply = _drafted()
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)
    body = DRAFT_BODY + " Reach me at an.nguyen@example.com."

    client.post(
        f"/api/agent/turns/{turn.id}/ticket",
        {"subject": DRAFT_SUBJECT, "body": body},
        content_type="application/json",
    )

    ticket = _ticket(AgentTurn.objects.get(id=turn.id))
    assert "an.nguyen@example.com" not in ticket.body_masked
    assert PiiQuarantine.objects.filter(ticket=ticket).exists()


@pytest.mark.django_db
def test_an_edited_ticket_whose_masking_fails_opens_at_mask_failed(
    employee_user, api_as, engine, queued
):
    engine.reply = _drafted()
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)
    engine.ner_fails = True

    client.post(
        f"/api/agent/turns/{turn.id}/ticket",
        {"subject": DRAFT_SUBJECT, "body": DRAFT_BODY},
        content_type="application/json",
    )

    assert _ticket(AgentTurn.objects.get(id=turn.id)).pii_level == "mask_failed"


@pytest.mark.django_db
def test_a_ticket_too_short_to_submit_is_refused(employee_user, api_as, engine, queued):
    engine.reply = _drafted()
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)

    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket",
        {"subject": "VPN", "body": "help"},
        content_type="application/json",
    )

    assert response.status_code == 422
    assert AgentTurn.objects.get(id=turn.id).handoff_ticket is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "broken",
    [
        {"proposed_ticket_subject": "x" * 201},
        {"proposed_ticket_body": "short"},
        {"proposed_ticket_body": None},
    ],
    ids=["subject over the cap", "body too short", "no body"],
)
def test_a_draft_no_person_could_submit_is_dropped(employee_user, api_as, engine, queued, broken):
    engine.reply = {**_drafted(), **broken}
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert (turn.stop_reason, turn.proposed_ticket_subject, turn.proposed_ticket_body) == (
        "agent_needs_staff",
        "",
        "",
    )
    shown = client.get(f"/api/agent/turns/{turn.id}").json()["ticket_draft"]
    assert shown == {
        "subject": FOLDER,
        "body": FOLDER,
        "drafted": False,
        "draftable": True,
        "startable": [],
    }


@pytest.mark.django_db
def test_a_draft_after_a_flagged_result_is_not_kept(employee_user, api_as, engine, queued):
    engine.reply = _drafted(steps=[_step(1, "GET", injection_flagged=True)])
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)

    turn.refresh_from_db()
    assert turn.stop_reason == "agent_injection_in_result"
    assert (turn.proposed_ticket_subject, turn.proposed_ticket_body) == ("", "")
    ticket = _ask(client, turn)
    assert (ticket.subject_masked, ticket.body_masked) == (FOLDER, FOLDER)


@pytest.mark.django_db
def test_a_failed_turn_offers_its_message_as_the_ticket(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("schema_invalid")
    client = api_as(employee_user)
    turn = _start(client, FOLDER)

    agent_turns.run(turn.id)
    shown = client.get(f"/api/agent/turns/{turn.id}").json()

    assert shown["ticket_offered"] is True
    assert shown["ticket_draft"] == {
        "subject": FOLDER,
        "body": FOLDER,
        "drafted": False,
        "draftable": True,
        "startable": [],
    }
    ticket = _ask(client, turn)
    assert (ticket.subject_masked, ticket.body_masked) == (FOLDER, FOLDER)


@pytest.mark.django_db
def test_staff_read_the_conversation_up_to_the_turn_that_handed_off(
    employee_user, technician_user, api_as, engine, queued
):
    client = api_as(employee_user)
    engine.reply = _replied("Which folder do you mean?")
    first = _start(client, "I can't open a shared folder.")
    agent_turns.run(first.id)
    engine.reply = _drafted()
    second = _start(client, FOLDER, conversation=str(first.conversation_id))
    agent_turns.run(second.id)
    ticket = _ask(client, second)
    engine.reply = _replied("Anything else?")
    later = _start(
        client, "Thanks, also my mouse is broken.", conversation=str(first.conversation_id)
    )
    agent_turns.run(later.id)
    AgentTurn.objects.filter(id=first.id).update(pii_level="mask_failed")

    detail = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/detail").json()

    assert [(t["seq"], t["message_masked"], t["reply"]) for t in detail["agent_conversation"]] == [
        (first.seq, None, "Which folder do you mean?"),
        (second.seq, FOLDER, FOLDER_TEXT),
    ]


# ── drafting an offered ticket on request (ADR-0073) ──

DRAFT = {"subject": "VPN drops every ten minutes", "body": "My VPN drops every ten minutes."}


def _draft(client: Client, turn: AgentTurn):
    return client.post(
        f"/api/agent/turns/{turn.id}/ticket-draft", {}, content_type="application/json"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "draft",
    [httpx.ConnectError("down"), {"subject": "x", "body": "too short"}],
    ids=["ai-engine down", "a draft no person could submit"],
)
def test_a_failed_draft_offers_the_message_and_keeps_the_reason(
    employee_user, api_as, engine, queued, draft
):
    engine.reply = _handed_off("step_limit")
    engine.draft = draft
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    response = _draft(client, turn)

    assert response.status_code == 200, response.content
    offered = response.json()["ticket_draft"]
    assert offered["drafted"] is False
    assert (offered["subject"], offered["body"]) != (DRAFT["subject"], DRAFT["body"])
    assert offered["body"] == turn.message_masked
    turn.refresh_from_db()
    assert (turn.state, turn.stop_reason) == ("handed_off", "agent_step_limit")
    assert turn.offers_ticket() and not turn.has_ticket_draft()


@pytest.mark.django_db
@pytest.mark.parametrize("stop", ["injection", "tool_failed"])
def test_an_injection_hand_off_is_never_drafted(employee_user, api_as, engine, queued, stop):
    flagged = stop == "tool_failed"
    engine.reply = _handed_off(
        "injection_in_result" if flagged else "injection",
        steps=[_step(1, injection_flagged=True)] if flagged else [],
    )
    engine.draft = DRAFT
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    response = _draft(client, turn)

    assert response.status_code == 200, response.content
    assert response.json()["ticket_draft"] == {
        "subject": AgentTurn.objects.get(id=turn.id).ticket_draft()[0],
        "body": turn.message_masked,
        "drafted": False,
        "draftable": False,
        "startable": [],
    }
    assert engine.draft_bodies == []


@pytest.mark.django_db
def test_a_draft_is_never_written_from_tool_results(employee_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed", steps=[_step(1, result={"secret": "tool text"})])
    engine.draft = DRAFT
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    _draft(client, turn)

    (body,) = engine.draft_bodies
    assert body["turns"] == [{"message_masked": turn.message_masked, "reply": "", "choices": []}]
    assert "tool text" not in json.dumps(body)


@pytest.mark.django_db
def test_an_on_purpose_draft_is_not_redrafted(employee_user, api_as, engine, queued):
    engine.reply = _needs_staff(
        proposed_ticket_subject="Finance Reports folder access",
        proposed_ticket_body="I need access to the Finance Reports folder.",
    )
    engine.draft = DRAFT
    client = api_as(employee_user)
    turn = _start(client, FOLDER)
    agent_turns.run(turn.id)

    offered = _draft(client, turn).json()["ticket_draft"]

    assert offered["subject"] == "Finance Reports folder access"
    assert (offered["drafted"], offered["draftable"]) == (True, False)
    assert engine.draft_bodies == []


@pytest.mark.django_db
def test_a_turn_that_offers_no_ticket_refuses_a_draft(employee_user, api_as, engine, queued):
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)

    response = _draft(client, turn)

    assert (response.status_code, response.json()["code"]) == (409, "no_ticket_offered")
    assert engine.draft_bodies == []


@pytest.mark.django_db
def test_someone_elses_turn_is_not_drafted(employee_user, manager_user, api_as, engine, queued):
    engine.reply = _handed_off("tool_failed")
    engine.draft = DRAFT
    turn = _start(api_as(employee_user))
    agent_turns.run(turn.id)

    response = _draft(api_as(manager_user), turn)

    assert (response.status_code, response.json()["code"]) == (404, "conversation_not_found")
    assert engine.draft_bodies == []


@pytest.mark.django_db
def test_a_limit_hand_off_offers_a_drafted_ticket_that_opens_as_drafted(
    employee_user, api_as, engine, queued
):
    engine.reply = _handed_off("step_limit")
    engine.draft = DRAFT
    client = api_as(employee_user)
    turn = _start(client)
    agent_turns.run(turn.id)
    before = client.get(f"/api/agent/turns/{turn.id}").json()["ticket_draft"]

    offered = _draft(client, turn).json()["ticket_draft"]
    again = _draft(client, turn).json()["ticket_draft"]
    ticket = _ask(client, turn)

    assert (before["drafted"], before["draftable"]) == (False, True)
    assert offered == {**DRAFT, "drafted": True, "draftable": False, "startable": []} == again
    assert len(engine.draft_bodies) == 1
    assert (ticket.subject_masked, ticket.body_masked) == (DRAFT["subject"], DRAFT["body"])
    assert AuditLog.objects.get(event="agent_handoff_ticket_requested").payload["drafted"] is True


@pytest.mark.django_db
def test_a_no_page_reply_offers_a_drafted_ticket_from_the_conversation(
    employee_user, api_as, engine, queued
):
    client = api_as(employee_user)
    first = _start(client, "Where do I set up the VPN?")
    agent_turns.run(first.id)
    engine.reply = _replied("I found no page on that.")
    engine.draft = DRAFT
    turn = _start(client, "It still drops.", conversation=str(first.conversation_id))
    _searched(turn, 0)
    agent_turns.run(turn.id)

    offered = _draft(client, turn).json()["ticket_draft"]

    assert offered["drafted"] is True
    (body,) = engine.draft_bodies
    assert body["language"] == "en"
    assert [(t["message_masked"], t["reply"]) for t in body["turns"]] == [
        ("Where do I set up the VPN?", "Done."),
        ("It still drops.", "I found no page on that."),
    ]


@pytest.mark.django_db
def test_console_page_context_is_stored_forwarded_validated_and_dropped_on_chat(
    employee_user, technician_user, api_as, engine, queued
):
    tech_client = api_as(technician_user)
    page_ctx = {
        "path": "/tickets/ST-0042",
        "page_label": "Ticket detail",
        "entity_kind": "ticket",
        "entity_id": "ST-0042",
        "query": {"scope": "mine"},
        "visible_ids": ["ST-0042"],
        "summary": {"tab": "activity", "status": "Open"},
    }
    resp = tech_client.post(
        "/api/agent/turns",
        {"message": "Summarize this ticket.", "surface": "console", "page_context": page_ctx},
        content_type="application/json",
    )
    assert resp.status_code == 202, resp.content
    console_turn = AgentTurn.objects.get(id=resp.json()["turn_id"])
    assert console_turn.page_context == page_ctx
    agent_turns.run(console_turn.id)
    assert engine.turn_bodies[-1]["page_context"] == page_ctx

    bad_resp = tech_client.post(
        "/api/agent/turns",
        {
            "message": "Check this page.",
            "surface": "console",
            "page_context": {"path": "tickets/ST-0042"},
        },
        content_type="application/json",
    )
    assert bad_resp.status_code == 422

    emp_client = api_as(employee_user)
    chat_resp = emp_client.post(
        "/api/agent/turns",
        {"message": "Hello, help me please.", "surface": "chat", "page_context": page_ctx},
        content_type="application/json",
    )
    assert chat_resp.status_code == 202, chat_resp.content
    chat_turn = AgentTurn.objects.get(id=chat_resp.json()["turn_id"])
    assert chat_turn.page_context is None
    agent_turns.run(chat_turn.id)
    assert engine.turn_bodies[-1]["page_context"] is None


@pytest.mark.django_db
def test_conversations_list_filters_by_surface(technician_user, api_as, engine, queued):
    client = api_as(technician_user)
    chat_turn = _start(client, "Hello from chat surface.", surface="chat")
    console_turn = _start(client, "Hello from console surface.", surface="console")

    all_ids = [c["conversation_id"] for c in client.get("/api/agent/conversations").json()]
    console_ids = [
        c["conversation_id"] for c in client.get("/api/agent/conversations?surface=console").json()
    ]
    chat_ids = [
        c["conversation_id"] for c in client.get("/api/agent/conversations?surface=chat").json()
    ]

    assert str(chat_turn.conversation_id) in all_ids
    assert str(console_turn.conversation_id) in all_ids
    assert console_ids == [str(console_turn.conversation_id)]
    assert chat_ids == [str(chat_turn.conversation_id)]


@pytest.mark.django_db
def test_sweep_syncs_pending_actions_when_expiring(technician_user):
    from datetime import timedelta

    from django.utils import timezone

    from apps.agent.models import AgentAction, AgentActionKind, AgentActionState

    conv = AgentConversation.objects.create(user=technician_user, surface="console")
    turn = AgentTurn.objects.create(
        conversation=conv,
        seq=1,
        message_masked="Take tickets",
        pii_level="routine",
        session_family=uuid.uuid4(),
        state="replied",
        pending_actions=2,
    )
    past = timezone.now() - timedelta(minutes=5)
    for seq in (1, 2):
        AgentAction.objects.create(
            user=technician_user,
            conversation=conv,
            turn=turn,
            kind=AgentActionKind.CONFIRM.value,
            tool="take_ticket",
            method="POST",
            path=f"/api/tickets/TK-{seq}/take",
            arguments={},
            target_kind="ticket",
            target_ref=f"TK-{seq}",
            group_seq=seq,
            expires_at=past,
        )

    result = agent_turns.sweep()

    assert result.actions_expired == 2
    turn.refresh_from_db()
    assert turn.pending_actions == 0
    assert AgentAction.objects.filter(turn=turn, state=AgentActionState.EXPIRED.value).count() == 2
