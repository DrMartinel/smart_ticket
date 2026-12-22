"""Applying what an agent left: a confirm runs only as proposed, a draft is a person's decision
(BR-F15-06, BR-F15-07, ADR-0006)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError, transaction
from django.conf import settings
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.models import RefusedCall, User
from apps.accounts.testing import api_client_for
from apps.agent.models import AgentAction, AgentActionState
from apps.agent.testing import as_agent, runbook_item
from apps.agent.services.actions import AgentCall
from apps.agent.services.turns import agent_turns
from apps.audit.context import audit_context
from apps.audit.models import AuditLog
from apps.itsm_mock.clients.executors import RunbookError
from apps.itsm_mock.services.runbooks import runbooks
from apps.review.models import DecidedVia, ReviewAction, ReviewDecision
from apps.security.models import SecurityAlert
from apps.teams.models import Department
from apps.teams.testing import join
from apps.tickets.models import PiiAccessLog, PiiQuarantine, Ticket
from apps.tickets.utils.crypto import build_quarantine_entries
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.router import ReviewQueue

pytestmark = pytest.mark.django_db


def proposed_claim(technician, item) -> AgentAction:
    response = as_agent(technician, "claim_review_item").post(f"/api/review/items/{item.id}/claim")
    assert response.status_code == 202
    return AgentAction.objects.get(id=response.json()["action_id"])


def apply(client, path: str, action: AgentAction, body: dict | None = None):
    headers = {"HTTP_X_AGENT_ACTION": str(action.id)}
    if body is None:
        return client.post(path, **headers)
    return client.post(path, body, content_type="application/json", **headers)


def test_a_confirmed_call_runs_as_the_user_and_is_audited_via_the_agent(
    technician_user, employee_user
):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)

    response = apply(api_client_for(technician_user), f"/api/review/items/{item.id}/claim", action)

    assert response.status_code == 200
    item.refresh_from_db()
    assert item.state == "claimed"
    assert item.claimed_by == technician_user
    action.refresh_from_db()
    assert action.state == AgentActionState.APPLIED.value
    assert action.resolved_by == technician_user
    row = AuditLog.objects.get(event="agent_action_applied")
    assert row.actor_id == technician_user.id
    assert row.payload["via"] == "agent"
    assert row.payload["agent_action_id"] == str(action.id)
    assert row.payload["confirmed_by"] == str(technician_user.id)


def test_a_confirm_applied_to_another_target_is_refused(technician_user, employee_user):
    item, other = runbook_item(employee_user), runbook_item(employee_user)
    action = proposed_claim(technician_user, item)

    response = apply(api_client_for(technician_user), f"/api/review/items/{other.id}/claim", action)

    assert response.status_code == 409
    assert response.json()["code"] == "agent_action_mismatch"
    other.refresh_from_db()
    assert other.state == "pending"
    action.refresh_from_db()
    assert action.state == AgentActionState.PENDING.value


def test_a_confirm_hash_covers_the_body():
    request = RequestFactory().post("/api/tickets/TKT-1/comments")
    proposed = AgentCall.of(request, {"public_id": "TKT-1", "body": "Đã khởi động lại máy"})
    same = AgentCall.of(request, {"public_id": "TKT-1", "body": "Đã khởi động lại máy"})
    edited = AgentCall.of(request, {"public_id": "TKT-1", "body": "Đã khởi động lại máy, vẫn lỗi"})

    assert proposed.sha256() == same.sha256()
    assert proposed.sha256() != edited.sha256()


def test_an_agent_cannot_apply_an_action(technician_user, employee_user):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)

    response = apply(
        as_agent(technician_user, "claim_review_item"), f"/api/review/items/{item.id}/claim", action
    )

    assert response.status_code == 202
    assert response.json()["action_id"] != str(action.id)
    item.refresh_from_db()
    assert item.state == "pending"
    action.refresh_from_db()
    assert action.state == AgentActionState.PENDING.value


def test_an_expired_action_is_refused_and_marked(technician_user, employee_user):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)
    AgentAction.objects.filter(id=action.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )

    response = apply(api_client_for(technician_user), f"/api/review/items/{item.id}/claim", action)

    assert response.status_code == 410
    assert response.json()["code"] == "agent_action_expired"
    action.refresh_from_db()
    assert action.state == AgentActionState.EXPIRED.value


def test_someone_elses_action_is_not_theirs_to_apply(technician_user, employee_user, manager_user):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)

    response = apply(api_client_for(manager_user), f"/api/review/items/{item.id}/claim", action)

    assert response.status_code == 409
    assert response.json()["code"] == "agent_action_not_pending"
    item.refresh_from_db()
    assert item.state == "pending"


def test_a_failed_apply_leaves_the_action_pending(technician_user, employee_user, manager_user):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)
    api_client_for(manager_user).post(f"/api/review/items/{item.id}/claim")

    response = apply(api_client_for(technician_user), f"/api/review/items/{item.id}/claim", action)

    assert response.status_code == 409
    action.refresh_from_db()
    assert action.state == AgentActionState.PENDING.value


def test_an_applied_draft_is_the_persons_decision(technician_user, employee_user):
    item = runbook_item(employee_user)
    drafted = as_agent(technician_user).post(
        f"/api/review/items/{item.id}/decide",
        {"action_taken": "approve", "time_spent_sec": 0},
        content_type="application/json",
    )
    draft = AgentAction.objects.get(id=drafted.json()["details"]["draft_id"])

    response = apply(
        api_client_for(technician_user),
        f"/api/review/items/{item.id}/decide",
        draft,
        {"action_taken": "reject", "override_reason": "not for VPN admins", "time_spent_sec": 40},
    )

    assert response.status_code == 200
    decision = ReviewDecision.objects.get(review_item=item)
    assert decision.reviewer == technician_user
    assert decision.action_taken == "reject"
    assert decision.decided_via == DecidedVia.HUMAN.value
    assert decision.from_agent_action_id == draft.id
    draft.refresh_from_db()
    assert draft.state == AgentActionState.APPLIED.value
    row = AuditLog.objects.get(event="agent_action_applied")
    assert row.actor_id == technician_user.id
    assert row.payload["agent_draft_id"] == str(draft.id)
    assert "via" not in row.payload


def test_a_decision_cannot_be_stored_as_made_by_anyone_but_a_person(technician_user, employee_user):
    item = runbook_item(employee_user)

    with pytest.raises(IntegrityError), transaction.atomic():
        ReviewDecision.objects.create(
            review_item=item,
            reviewer=technician_user,
            action_taken=ReviewAction.APPROVE.value,
            time_spent_sec=1,
            decided_via="agent",
        )


def test_a_runbook_refuses_an_approval_not_made_by_a_person(
    technician_user, employee_user, monkeypatch
):
    item = runbook_item(employee_user)
    ReviewDecision.objects.create(
        review_item=item,
        reviewer=technician_user,
        action_taken=ReviewAction.APPROVE.value,
        time_spent_sec=1,
    )
    monkeypatch.setattr(
        ReviewDecision, "decided_via", property(lambda self: "agent", lambda self, value: None)
    )

    with pytest.raises(RunbookError) as refused:
        runbooks.approval_of(item)

    assert refused.value.code.value == "approver_not_a_person"


def test_audit_rows_inside_a_context_carry_its_fields():
    with audit_context({"via": "agent", "agent_turn_id": "t-1"}):
        inside = AuditLog.objects.record("x", actor_type="human", payload={"a": 1})
    outside = AuditLog.objects.record("y", actor_type="human", payload={"a": 1})

    assert inside.payload == {"a": 1, "via": "agent", "agent_turn_id": "t-1"}
    assert outside.payload == {"a": 1}


def test_a_malformed_action_id_is_refused(technician_user, employee_user):
    item = runbook_item(employee_user)

    response = api_client_for(technician_user).post(
        f"/api/review/items/{item.id}/claim", HTTP_X_AGENT_ACTION=str(uuid.uuid4())[:8]
    )

    assert response.status_code == 409
    assert response.json()["code"] == "agent_action_not_pending"


def test_a_draft_applied_to_another_item_is_refused(technician_user, employee_user):
    item, other = runbook_item(employee_user), runbook_item(employee_user)
    drafted = as_agent(technician_user).post(
        f"/api/review/items/{item.id}/decide",
        {"action_taken": "approve", "time_spent_sec": 0},
        content_type="application/json",
    )
    draft = AgentAction.objects.get(id=drafted.json()["details"]["draft_id"])

    response = apply(
        api_client_for(technician_user),
        f"/api/review/items/{other.id}/decide",
        draft,
        {"action_taken": "approve", "time_spent_sec": 0},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "agent_action_mismatch"
    assert not ReviewDecision.objects.exists()


def test_an_agent_call_the_user_may_not_make_stores_nothing(employee_user, technician_user):
    item = runbook_item(technician_user)

    response = as_agent(employee_user).post(
        f"/api/review/items/{item.id}/decide",
        {"action_taken": "approve", "time_spent_sec": 0},
        content_type="application/json",
    )

    assert response.status_code == 403
    assert response.json()["code"] == "permission_missing"
    assert not AgentAction.objects.exists()


def test_a_refused_apply_keeps_its_access_denied_row(technician_user, employee_user):
    item = runbook_item(employee_user, ReviewQueue.INJECTION)
    drafted = as_agent(technician_user).post(
        f"/api/review/items/{item.id}/decide",
        {"action_taken": "approve", "time_spent_sec": 0},
        content_type="application/json",
    )
    draft = AgentAction.objects.get(id=drafted.json()["details"]["draft_id"])

    response = apply(
        api_client_for(technician_user),
        f"/api/review/items/{item.id}/decide",
        draft,
        {"action_taken": "approve", "time_spent_sec": 0},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "permission_missing"
    row = AuditLog.objects.get(event="access_denied")
    assert row.payload["permission"] == "urn:smart-ticket:perm:security:queue:work"
    assert RefusedCall.objects.filter(user=technician_user).exists()
    draft.refresh_from_db()
    assert draft.state == AgentActionState.PENDING.value


def test_a_rate_limited_reveal_through_a_draft_is_recorded_and_alerted(employee_user):
    security = User.objects.create_user(username="anh.lh", password="x", role="security")
    entries = build_quarantine_entries({"[CCCD_1]": "001203004567"})
    ticket = Ticket.objects.create(
        public_id="TKT-AG-REVEAL",
        reporter=employee_user,
        subject_masked="Account locked",
        body_masked="CCCD [CCCD_1]",
        pii_level=PIILevel.CRITICAL.value,
        pii_map={ph: str(e.ref) for ph, e in entries.items()},
    )
    PiiQuarantine.objects.store(ticket, entries)
    for _ in range(settings.THRESHOLDS.pii_reveal.max_per_user_per_hour):
        PiiAccessLog.objects.create(
            ref=ticket.pii_map["[CCCD_1]"],
            actor=security,
            ticket=ticket,
            placeholder="[CCCD_1]",
            reason_code="security_investigation",
            reason="earlier reveal",
        )
    url = f"/api/tickets/{ticket.public_id}/quarantine/reveal"
    body = {
        "placeholder": "[CCCD_1]",
        "reason_code": "security_investigation",
        "reason": "Checking the identity number against the HR record",
    }
    drafted = as_agent(security, "draft_pii_reveal").post(
        url, body, content_type="application/json"
    )
    draft = AgentAction.objects.get(id=drafted.json()["details"]["draft_id"])

    response = apply(api_client_for(security), url, draft, body)

    assert response.status_code == 429
    assert AuditLog.objects.filter(event="pii_reveal_refused").exists()
    assert SecurityAlert.objects.filter(kind="reveal_rate_limited").exists()
    draft.refresh_from_db()
    assert draft.state == AgentActionState.PENDING.value


def test_an_applied_action_cannot_be_applied_again(technician_user, employee_user):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)
    client = api_client_for(technician_user)

    first = apply(client, f"/api/review/items/{item.id}/claim", action)
    second = apply(client, f"/api/review/items/{item.id}/claim", action)

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["code"] == "agent_action_not_pending"
    assert AuditLog.objects.filter(event="agent_action_applied").count() == 1


def test_a_failed_applied_audit_row_does_not_reopen_a_done_action(
    technician_user, employee_user, monkeypatch
):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)
    manager = type(AuditLog.objects)
    record = manager.record

    def fails_on_applied(self, event, *args, **kwargs):
        if event == "agent_action_applied":
            raise DatabaseError("connection lost")
        return record(self, event, *args, **kwargs)

    monkeypatch.setattr(manager, "record", fails_on_applied)

    with pytest.raises(DatabaseError):
        apply(api_client_for(technician_user), f"/api/review/items/{item.id}/claim", action)

    item.refresh_from_db()
    assert item.state == "claimed"
    action.refresh_from_db()
    assert action.state == AgentActionState.APPLIED.value


def test_an_agent_call_with_an_overlong_path_is_refused_and_audited(manager_user):
    public_id = "T" * 400

    response = as_agent(manager_user, "take_ticket").post(
        f"/api/tickets/{public_id}/take", {"expected_version": 1}, content_type="application/json"
    )

    assert response.status_code == 422
    assert response.json()["code"] == "agent_action_path_too_long"
    assert not AgentAction.objects.exists()
    row = AuditLog.objects.get(event="agent_call_refused")
    assert row.payload["reason"] == "agent_action_path_too_long"
    assert row.payload["via"] == "agent"


def test_a_second_confirm_on_a_target_with_one_waiting_is_refused_and_audited(
    technician_user, employee_user
):
    item = runbook_item(employee_user)
    client = as_agent(technician_user, "claim_review_item")
    first = client.post(f"/api/review/items/{item.id}/claim")

    again = client.post(f"/api/review/items/{item.id}/claim")

    assert first.status_code == 202 and again.status_code == 409
    assert again.json()["code"] == "agent_action_pending"
    assert [str(i) for i in AgentAction.objects.values_list("id", flat=True)] == [
        first.json()["action_id"]
    ]
    row = AuditLog.objects.get(event="agent_call_refused")
    assert row.payload["reason"] == "agent_action_pending"


@pytest.mark.parametrize("ended", ["applied", "expired"])
def test_a_confirm_no_longer_waiting_does_not_block_a_new_one(
    technician_user, employee_user, ended
):
    item = runbook_item(employee_user)
    client = as_agent(technician_user, "claim_review_item")
    first = AgentAction.objects.get(
        id=client.post(f"/api/review/items/{item.id}/claim").json()["action_id"]
    )
    if ended == "applied":
        AgentAction.objects.filter(id=first.id).update(state=AgentActionState.APPLIED.value)
    else:
        AgentAction.objects.filter(id=first.id).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

    second = client.post(f"/api/review/items/{item.id}/claim")

    assert second.status_code == 202


def test_a_confirm_on_another_target_is_not_blocked(technician_user, employee_user):
    client = as_agent(technician_user, "claim_review_item")
    client.post(f"/api/review/items/{runbook_item(employee_user).id}/claim")

    other = client.post(f"/api/review/items/{runbook_item(employee_user).id}/claim")

    assert other.status_code == 202


def _ticket_for(reporter, *, status=None, team=None):
    return Ticket.objects.create(
        public_id=f"TKT-GRP-{uuid.uuid4().hex[:6]}",
        reporter=reporter,
        subject_masked="Need help",
        body_masked="Help please",
        pii_level=PIILevel.ROUTINE.value,
        workflow_status=status,
        team=team,
        assigned_team=team.code if team else "",
    )


def test_actions_beyond_the_turn_limit_are_refused_and_not_stored(technician_user, employee_user):
    from apps.agent.models import AgentTurn

    tickets = [_ticket_for(employee_user) for _ in range(4)]
    client = as_agent(technician_user, "take_ticket")
    action_ids = []
    for seq, t in enumerate(tickets[:3], start=1):
        res = client.post(
            f"/api/tickets/{t.public_id}/take",
            {"expected_version": t.version},
            content_type="application/json",
        )
        assert res.status_code == 202
        aid = res.json()["action_id"]
        action_ids.append(aid)
        assert AgentAction.objects.get(id=aid).group_seq == seq

    turn_id = AgentAction.objects.get(id=action_ids[0]).turn_id
    assert AgentTurn.objects.get(id=turn_id).pending_actions == 3

    fourth = client.post(
        f"/api/tickets/{tickets[3].public_id}/take",
        {"expected_version": tickets[3].version},
        content_type="application/json",
    )
    assert fourth.status_code == 429
    assert fourth.json()["code"] == "agent_action_limit"
    assert AgentAction.objects.filter(turn_id=turn_id).count() == 3


def test_a_second_versioned_action_on_a_target_is_refused(technician_user, employee_user):
    from apps.lifecycle.domain.vocabulary import StatusKind, TransitionPolicy
    from apps.lifecycle.request_schema import StatusIn, TransitionIn, WorkflowIn
    from apps.lifecycle.services.config import workflow_config

    wf = workflow_config.create_workflow(
        WorkflowIn(name=f"WF-{uuid.uuid4().hex[:6]}", transition_policy=TransitionPolicy.STRICT),
        actor=technician_user,
    )
    active_from = wf.statuses.get(key="auto_routed")
    waiting = workflow_config.add_status(wf, StatusIn(name="Waiting", kind=StatusKind.ACTIVE))
    workflow_config.add_transition(
        wf, TransitionIn(from_status_id=active_from.id, to_status_id=waiting.id, name="Wait")
    )
    ticket = _ticket_for(employee_user, status=active_from)
    client = as_agent(technician_user, "take_ticket")

    first = client.post(
        f"/api/tickets/{ticket.public_id}/take",
        {"expected_version": ticket.version},
        content_type="application/json",
    )
    assert first.status_code == 202

    second = client.post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        {"status_id": str(waiting.id), "expected_version": ticket.version},
        content_type="application/json",
    )
    assert second.status_code == 409
    assert second.json()["code"] == "agent_action_conflicts"


def test_actions_in_a_group_apply_independently(technician_user, manager_user, employee_user):
    from apps.agent.models import AgentTurn

    team, _ = Department.objects.get_or_create(
        slug="access", defaults={"code": "access", "name": "Access"}
    )
    join(team, technician_user)
    tickets = [_ticket_for(employee_user, team=team) for _ in range(3)]
    client = as_agent(technician_user, "take_ticket")
    actions = [
        AgentAction.objects.get(
            id=client.post(
                f"/api/tickets/{t.public_id}/take",
                {"expected_version": t.version},
                content_type="application/json",
            ).json()["action_id"]
        )
        for t in tickets
    ]
    # Another technician takes the second ticket first so its apply conflicts.
    Ticket.objects.filter(pk=tickets[1].pk).update(
        version=tickets[1].version + 1,
        assigned_to=manager_user,
    )

    tech = api_client_for(technician_user)
    r1 = apply(
        tech,
        f"/api/tickets/{tickets[0].public_id}/take",
        actions[0],
        {"expected_version": tickets[0].version},
    )
    r2 = apply(
        tech,
        f"/api/tickets/{tickets[1].public_id}/take",
        actions[1],
        {"expected_version": tickets[1].version},
    )
    r3 = apply(
        tech,
        f"/api/tickets/{tickets[2].public_id}/take",
        actions[2],
        {"expected_version": tickets[2].version},
    )

    assert r1.status_code == 200
    assert r2.status_code == 409
    assert r3.status_code == 200
    assert AgentTurn.objects.get(id=actions[0].turn_id).pending_actions == 1


def test_the_sweep_supersedes_an_action_whose_ticket_moved(technician_user, employee_user):
    moved, still = _ticket_for(employee_user), _ticket_for(employee_user)
    client = as_agent(technician_user, "take_ticket")
    actions = [
        AgentAction.objects.get(
            id=client.post(
                f"/api/tickets/{t.public_id}/take",
                {"expected_version": t.version},
                content_type="application/json",
            ).json()["action_id"]
        )
        for t in (moved, still)
    ]
    Ticket.objects.filter(pk=moved.pk).update(version=moved.version + 1)

    result = agent_turns.sweep()

    assert result.actions_superseded == 1
    for action in actions:
        action.refresh_from_db()
    assert [a.state for a in actions] == ["superseded", "pending"]
    actions[0].turn.refresh_from_db()
    assert actions[0].turn.pending_actions == 1


@pytest.mark.parametrize(
    ("state", "ended"), [("resolved", "superseded"), ("claimed", "pending"), ("pending", "pending")]
)
def test_the_sweep_supersedes_an_action_on_a_decided_review_only(
    technician_user, employee_user, state, ended
):
    item = runbook_item(employee_user)
    action = proposed_claim(technician_user, item)
    type(item).objects.filter(pk=item.pk).update(state=state)

    agent_turns.sweep()

    action.refresh_from_db()
    assert action.state == ended
