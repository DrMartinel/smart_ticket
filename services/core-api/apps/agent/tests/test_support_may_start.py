"""The person's leave for support to start a server, given when they send a turn's ticket
(F23 BR-F23-15)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.urls import resolve
from django.utils import timezone

from apps.accounts.models import User
from apps.agent.models import (
    START_MY_SERVER_ROUTE,
    AgentAction,
    AgentActionKind,
    AgentActionState,
    AgentConversation,
    AgentSurface,
    AgentTargetKind,
    AgentTurn,
    AgentTurnState,
)
from apps.audit.models import AuditLog
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.services.intake import ticket_intake

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def unqueued(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ticket_intake, "queue", lambda ticket: None)


def turn_of(person: User, chat: AgentConversation | None = None) -> AgentTurn:
    """The chat's next turn, which offers its person a ticket."""
    chat = chat or AgentConversation.objects.create(user=person, surface=AgentSurface.CHAT.value)
    return AgentTurn.objects.create(
        conversation=chat,
        seq=chat.turns.count() + 1,
        message_masked="Please start srv-1 for me.",
        pii_level=PIILevel.ROUTINE.value,
        session_family=uuid.uuid4(),
        state=AgentTurnState.HANDED_OFF.value,
        stop_reason="agent_needs_staff",
    )


def prepared(
    turn: AgentTurn,
    server_id: str = "srv-1",
    state: AgentActionState = AgentActionState.PENDING,
    route: str = START_MY_SERVER_ROUTE,
) -> AgentAction:
    """An action on a server the turn prepared for its person."""
    return AgentAction.objects.create(
        kind=AgentActionKind.CONFIRM.value,
        user=turn.conversation.user,
        conversation=turn.conversation,
        turn=turn,
        method="POST",
        route=route,
        path=route.replace("<server_id>", server_id),
        arguments={"server_id": server_id},
        arguments_sha256="0" * 64,
        target_kind=AgentTargetKind.SERVER.value,
        target_ref=server_id,
        state=state.value,
        expires_at=timezone.now() + timedelta(minutes=5),
    )


def send(client, turn: AgentTurn, **sent):
    response = client.post(
        f"/api/agent/turns/{turn.id}/ticket", sent, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    turn.refresh_from_db()
    return turn


def test_the_start_route_is_the_one_a_customer_s_start_is_prepared_on():
    assert resolve("/api/requester/infra/servers/srv-1/start").route == START_MY_SERVER_ROUTE


def test_a_prepared_start_is_offered_but_allows_nothing_by_itself(employee_user, api_as):
    turn = turn_of(employee_user)
    prepared(turn)
    client = api_as(employee_user)

    shown = client.get(f"/api/agent/turns/{turn.id}").json()

    assert shown["ticket_draft"]["startable"] == ["srv-1"]
    assert send(client, turn).support_may_start == []


def test_a_tick_is_kept_with_the_ticket_and_audited(employee_user, api_as):
    turn = turn_of(employee_user)
    prepared(turn)

    send(api_as(employee_user), turn, support_may_start=["srv-1"])

    assert turn.support_may_start == ["srv-1"]
    asked = AuditLog.objects.get(event="agent_handoff_ticket_requested")
    assert asked.payload["support_may_start"] == ["srv-1"]


def test_a_tick_for_a_server_no_start_was_prepared_for_is_dropped(employee_user, api_as):
    turn = turn_of(employee_user)
    prepared(turn)

    assert send(api_as(employee_user), turn, support_may_start=["srv-9"]).support_may_start == []


def test_a_second_send_cannot_add_a_tick(employee_user, api_as):
    turn = turn_of(employee_user)
    prepared(turn)
    client = api_as(employee_user)

    send(client, turn)

    assert send(client, turn, support_may_start=["srv-1"]).support_may_start == []


@pytest.mark.parametrize(
    ("state", "offered"),
    [
        (AgentActionState.PENDING, True),
        (AgentActionState.EXPIRED, True),
        (AgentActionState.DISMISSED, False),
        (AgentActionState.APPLIED, False),
        (AgentActionState.SUPERSEDED, False),
        (AgentActionState.OUTCOME_UNKNOWN, False),
    ],
)
def test_only_a_start_left_open_is_offered(employee_user, state, offered):
    turn = turn_of(employee_user)
    prepared(turn, state=state)

    assert bool(turn.prepared_starts()) is offered


def test_a_later_action_on_the_server_replaces_its_start(employee_user):
    turn = turn_of(employee_user)
    prepared(turn)
    prepared(turn, route="api/requester/infra/servers/<server_id>/stop")

    assert turn.prepared_starts() == []


def test_a_start_prepared_after_the_turn_or_in_another_chat_is_not_offered(employee_user):
    turn = turn_of(employee_user)
    prepared(turn_of(employee_user, turn.conversation))
    prepared(turn_of(employee_user))

    assert turn.prepared_starts() == []
