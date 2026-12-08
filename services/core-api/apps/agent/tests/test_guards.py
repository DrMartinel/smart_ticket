"""ADR-0047 argument guards and console ticket-resolution routes."""

from __future__ import annotations

import json
import uuid

import pytest
from django.http import HttpRequest
from django.test import RequestFactory

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, Caller, GuardDecision, require
from apps.accounts.testing import api_client_for
from apps.agent.models import (
    AgentAction,
    AgentActionKind,
    AgentActionState,
    AgentConversation,
    AgentConversationState,
    AgentSurface,
    AgentTargetKind,
    AgentTurn,
    AgentTurnState,
)
from apps.agent.services.actions import AgentOrigin
from apps.agent.testing import as_agent
from apps.audit.models import AuditLog
from apps.itsm_mock.models import Runbook
from apps.kb.models import KbArticle
from apps.kb.services.search import KbSearchResult
from apps.lifecycle.domain.rules import FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import StatusKind, TransitionPolicy
from apps.lifecycle.models import WorkflowStatus
from apps.lifecycle.request_schema import FieldIn, RuleIn, StatusIn, TransitionIn, WorkflowIn
from apps.lifecycle.services.config import workflow_config
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def _setup_ticket_with_workflow(
    reporter, *, assignee=None
) -> tuple[Ticket, WorkflowStatus, WorkflowStatus, uuid.UUID]:
    workflow = workflow_config.create_workflow(
        WorkflowIn(name=f"WF-{uuid.uuid4().hex[:6]}", transition_policy=TransitionPolicy.STRICT),
        actor=assignee or reporter,
    )
    active_from = workflow.statuses.get(key="auto_routed")
    waiting = workflow_config.add_status(
        workflow, StatusIn(name="Waiting on customer", kind=StatusKind.ACTIVE)
    )
    resolved = workflow_config.add_status(
        workflow, StatusIn(name="Resolved", kind=StatusKind.COMPLETED)
    )
    root_cause = workflow_config.add_field(
        workflow, FieldIn(name="Root cause", field_type=FieldType.TEXT)
    )
    workflow_config.add_transition(
        workflow,
        TransitionIn(
            from_status_id=active_from.id,
            to_status_id=waiting.id,
            name="Ask customer",
        ),
    )
    workflow_config.add_transition(
        workflow,
        TransitionIn(
            from_status_id=active_from.id,
            to_status_id=resolved.id,
            name="Resolve",
            rules=[RuleIn(field_id=root_cause.id, rule=RuleCode.REQUIRED)],
        ),
    )
    ticket = Ticket.objects.create(
        public_id=f"TKT-GRD-{uuid.uuid4().hex[:6]}",
        reporter=reporter,
        assigned_to=assignee,
        subject_masked="VPN drops",
        body_masked="VPN drops every 5 minutes",
        pii_level=PIILevel.ROUTINE.value,
        workflow_status=active_from,
    )
    return ticket, waiting, resolved, root_cause.id


def test_a_guard_cannot_lower_a_tier(technician_user):
    @require(
        Permission.TICKETS_MOVE,
        agent=AgentTier.CONFIRM,
        target=AgentTargetKind.TICKET,
        guard=lambda req, kw: GuardDecision.raise_to(
            AgentTier.READ, guard="test.lower", reason="bad"
        ),
    )
    def handler(request, public_id: str):
        return {"ok": True}

    request: HttpRequest = RequestFactory().post("/api/lifecycle/tickets/TKT-1/move")
    conv = AgentConversation.objects.create(
        user=technician_user,
        surface=AgentSurface.CONSOLE.value,
        state=AgentConversationState.ACTIVE.value,
    )
    turn = AgentTurn.objects.create(
        conversation=conv,
        seq=1,
        message_masked="move",
        session_family=uuid.uuid4(),
        state=AgentTurnState.RUNNING.value,
    )
    request.auth = Caller(  # type: ignore[attr-defined]
        user=technician_user,
        route="/api/lifecycle/tickets/{public_id}/move",
        method="POST",
        agent=AgentOrigin(conv.id, turn.id, "move_ticket", 1, AgentSurface.CONSOLE.value),
    )
    with pytest.raises(AssertionError, match="lower"):
        handler(request, public_id="TKT-1")


def test_guards_never_run_for_a_person(manager_user, employee_user):
    ticket, waiting, _resolved, _field_id = _setup_ticket_with_workflow(
        employee_user, assignee=manager_user
    )

    response = api_client_for(manager_user).post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps(
            {"status_id": str(waiting.id), "force": True, "expected_version": ticket.version}
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    ticket.refresh_from_db()
    assert ticket.workflow_status_id == waiting.id
    assert not AgentAction.objects.exists()


def test_an_agent_move_with_force_is_refused_even_for_a_manager(manager_user, employee_user):
    ticket, waiting, _resolved, _field_id = _setup_ticket_with_workflow(
        employee_user, assignee=manager_user
    )

    response = as_agent(manager_user, "move_ticket").post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps(
            {"status_id": str(waiting.id), "force": True, "expected_version": ticket.version}
        ),
        content_type="application/json",
    )

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "agent_argument_refused"
    assert body["details"]["guard"] == "lifecycle.move.force"
    assert not AgentAction.objects.exists()
    row = AuditLog.objects.get(event="agent_argument_refused")
    assert row.actor_id == manager_user.id
    assert row.payload["guard"] == "lifecycle.move.force"
    assert row.payload["via"] == "agent"


def test_an_agent_move_to_an_active_status_is_confirm_202(technician_user, employee_user):
    ticket, waiting, _resolved, _field_id = _setup_ticket_with_workflow(
        employee_user, assignee=technician_user
    )

    response = as_agent(technician_user, "move_ticket").post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(waiting.id), "expected_version": ticket.version}),
        content_type="application/json",
    )

    assert response.status_code == 202
    action = AgentAction.objects.get(id=response.json()["action_id"])
    assert action.kind == AgentActionKind.CONFIRM.value
    assert action.target_kind == AgentTargetKind.TICKET.value
    assert action.target_ref == ticket.public_id
    ticket.refresh_from_db()
    assert ticket.workflow_status_id != waiting.id


def test_an_agent_move_to_a_completed_status_is_raised_to_a_draft(technician_user, employee_user):
    ticket, _waiting, resolved, _field_id = _setup_ticket_with_workflow(
        employee_user, assignee=technician_user
    )

    response = as_agent(technician_user, "move_ticket").post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(resolved.id), "expected_version": ticket.version}),
        content_type="application/json",
    )

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "human_only_action"
    assert body["details"]["raised_by"] == "lifecycle.move.completed_kind"
    draft = AgentAction.objects.get(id=body["details"]["draft_id"])
    assert draft.kind == AgentActionKind.DRAFT.value
    assert draft.state == AgentActionState.PENDING.value
    assert (draft.target_kind, draft.target_ref) == ("ticket", ticket.public_id)
    row = AuditLog.objects.get(event="agent_draft_created")
    assert row.payload["raised_from"] == "confirm"
    assert row.payload["guard"] == "lifecycle.move.completed_kind"


def test_an_agent_field_write_required_for_completion_is_raised_to_a_draft(
    technician_user, employee_user
):
    ticket, _waiting, _resolved, required_field_id = _setup_ticket_with_workflow(
        employee_user, assignee=technician_user
    )
    assert ticket.workflow_status is not None
    optional_field = workflow_config.add_field(
        ticket.workflow_status.workflow, FieldIn(name="Notes", field_type=FieldType.TEXT)
    )

    ok_response = as_agent(technician_user, "set_ticket_fields").put(
        f"/api/lifecycle/tickets/{ticket.public_id}/fields",
        json.dumps({"values": {str(optional_field.id): "checking logs"}}),
        content_type="application/json",
    )
    assert ok_response.status_code == 202

    raised_response = as_agent(technician_user, "set_ticket_fields").put(
        f"/api/lifecycle/tickets/{ticket.public_id}/fields",
        json.dumps({"values": {str(required_field_id): "expired cert"}}),
        content_type="application/json",
    )
    assert raised_response.status_code == 403
    body = raised_response.json()
    assert body["code"] == "human_only_action"
    assert body["details"]["raised_by"] == "lifecycle.fields.completed_required"


def test_console_agent_can_read_cues_runbooks_and_kb_search(
    monkeypatch, technician_user, employee_user
):
    ticket, _waiting, _resolved, _field_id = _setup_ticket_with_workflow(
        employee_user, assignee=technician_user
    )
    KbArticle.objects.create(
        slug="vpn-reset",
        title="Reset VPN",
        body="Steps",
        category="network",
    )
    Runbook.objects.create(
        code="unlock_user",
        title="Unlock user",
        executor="mock",
        is_active=True,
        approved_by=technician_user,
    )
    monkeypatch.setattr(
        "apps.kb.services.search.kb_search.run",
        lambda q: [
            KbSearchResult(
                slug="vpn-reset",
                title="Reset VPN",
                source_url="https://kb.local/vpn-reset",
                passage="Restart the VPN agent.",
                score=0.92,
            )
        ],
    )

    client = as_agent(technician_user, "search_kb")
    assert client.get("/api/kb?q=vpn").status_code == 200
    assert (
        client.post(
            "/api/kb/search",
            json.dumps({"query": "vpn reset"}),
            content_type="application/json",
        ).status_code
        == 200
    )
    assert client.get(f"/api/tickets/{ticket.public_id}/cues").status_code == 200
    assert client.get(f"/api/itsm/tickets/{ticket.public_id}/runbooks").status_code == 200


def test_console_agent_cannot_read_runbooks_on_uncovered_ticket(technician_user, employee_user):
    from apps.categories.models import Category

    hr = Category.objects.create(
        slug="hr-priv",
        name="HR Private",
        description="Private HR",
        is_private=True,
    )
    private_ticket = Ticket.objects.create(
        public_id=f"TKT-HR-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        category=hr.slug,
        subject_masked="HR issue",
        body_masked="Private HR ticket",
        pii_level=PIILevel.ROUTINE.value,
    )

    response = as_agent(technician_user, "list_ticket_runbooks").get(
        f"/api/itsm/tickets/{private_ticket.public_id}/runbooks"
    )

    assert response.status_code == 403
    assert response.json()["code"] == "permission_missing"


def test_console_agent_reads_sla_breaches_and_team_triage_with_scoping(
    technician_user, employee_user
):
    from datetime import timedelta

    from django.utils import timezone

    from apps.accounts.models import Department
    from apps.categories.models import Category
    from apps.sla.models import Calendar, Clock, ClockKind, ClockState, Policy
    from apps.sla.services.clocks import snapshot_of
    from apps.teams.testing import join

    team, _ = Department.objects.get_or_create(
        slug="access", defaults={"code": "access", "name": "Access"}
    )
    join(team, technician_user)
    public_ticket = Ticket.objects.create(
        public_id=f"TKT-PUB-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        team=team,
        assigned_team=team.code,
        subject_masked="Access locked",
        body_masked="Locked out",
        pii_level=PIILevel.ROUTINE.value,
    )
    hr = Category.objects.create(
        slug="hr-breach", name="HR", description="HR private", is_private=True
    )
    private_ticket = Ticket.objects.create(
        public_id=f"TKT-PRV-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        category=hr.slug,
        subject_masked="HR confidential",
        body_masked="Confidential",
        pii_level=PIILevel.ROUTINE.value,
    )
    policy = Policy.objects.first()
    calendar = policy.calendar if policy and policy.calendar else Calendar.objects.first()
    assert policy is not None and calendar is not None
    now = timezone.now()
    for t in (public_ticket, private_ticket):
        Clock.objects.create(
            ticket=t,
            kind=ClockKind.RESOLUTION.value,
            policy=policy,
            policy_snapshot=snapshot_of(policy, calendar),
            state=ClockState.BREACHED.value,
            started_at=now - timedelta(hours=2),
            elapsed_as_of=now,
            due_at=now - timedelta(hours=1),
            breached_at=now - timedelta(minutes=30),
        )

    tech_client = as_agent(technician_user, "list_sla_breaches")
    breach_res = tech_client.get("/api/sla/breaches")
    assert breach_res.status_code == 200
    breach_ids = {row["ticket"] for row in breach_res.json()["items"]}
    assert public_ticket.public_id in breach_ids
    assert private_ticket.public_id not in breach_ids

    assert tech_client.get("/api/teams").status_code == 200
    assert tech_client.get(f"/api/teams/{team.slug}/queue").status_code == 200
    assert tech_client.get(f"/api/teams/{team.slug}/workload").status_code == 200

    emp_client = as_agent(employee_user, "list_sla_breaches")
    assert emp_client.get("/api/sla/breaches").status_code == 403
    assert emp_client.get("/api/teams").status_code == 403


def test_incident_drafts_target_the_incident(manager_user, employee_user):
    from apps.accounts.models import Capability
    from apps.accounts.testing import grant_capability
    from apps.tickets.models import Incident

    grant_capability(manager_user, Capability.INCIDENT_MANAGER)

    ticket = Ticket.objects.create(
        public_id=f"TKT-INC-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        subject_masked="VPN down",
        body_masked="Cannot connect",
        pii_level=PIILevel.ROUTINE.value,
    )
    incident = Incident.objects.create(
        public_id=f"INC-2026-{uuid.uuid4().hex[:4]}",
        title="VPN outage",
        status="confirmed",
        stage="investigating",
        service="vpn",
        detected_by="manual",
    )

    client = as_agent(manager_user, "draft_incident_link")
    assert client.get("/api/incidents").status_code == 200
    assert client.get(f"/api/incidents/{incident.public_id}").status_code == 200

    link_res = client.post(
        f"/api/incidents/{incident.public_id}/links",
        json.dumps({"ticket_ids": [ticket.public_id]}),
        content_type="application/json",
    )
    assert link_res.status_code == 403
    assert link_res.json()["code"] == "human_only_action"
    link_draft = AgentAction.objects.get(id=link_res.json()["details"]["draft_id"])
    assert (link_draft.target_kind, link_draft.target_ref) == ("incident", incident.public_id)

    bcast_res = as_agent(manager_user, "draft_broadcast").post(
        f"/api/incidents/{incident.public_id}/broadcasts",
        json.dumps({"stage": "identified", "body_vi": "Đang xử lý", "body_en": "Investigating"}),
        content_type="application/json",
    )
    assert bcast_res.status_code == 403
    bcast_draft = AgentAction.objects.get(id=bcast_res.json()["details"]["draft_id"])
    assert (bcast_draft.target_kind, bcast_draft.target_ref) == ("incident", incident.public_id)


def test_kb_draft_guard_and_submit_tier(manager_user):
    client = as_agent(manager_user, "draft_kb_article")

    bad_kind = client.post(
        "/api/kb/drafts",
        json.dumps({"kind": "edit", "slug": "vpn-guide", "title": "T", "body": "B"}),
        content_type="application/json",
    )
    assert bad_kind.status_code == 403
    assert bad_kind.json()["code"] == "agent_argument_refused"
    assert bad_kind.json()["details"]["guard"] == "kb.drafts.kind"

    bad_tier = client.post(
        "/api/kb/drafts",
        json.dumps(
            {
                "kind": "create",
                "slug": "vpn-guide",
                "title": "T",
                "body": "B",
                "proposed_risk_tier": "low",
            }
        ),
        content_type="application/json",
    )
    assert bad_tier.status_code == 403
    assert bad_tier.json()["code"] == "agent_argument_refused"
    assert bad_tier.json()["details"]["guard"] == "kb.drafts.risk_tier"

    bad_gap = client.post(
        "/api/kb/drafts",
        json.dumps(
            {
                "kind": "create",
                "slug": "vpn-guide",
                "title": "T",
                "body": "B",
                "gap_cluster_id": str(uuid.uuid4()),
            }
        ),
        content_type="application/json",
    )
    assert bad_gap.status_code == 403
    assert bad_gap.json()["code"] == "agent_argument_refused"
    assert bad_gap.json()["details"]["guard"] == "kb.drafts.gap_cluster"

    ok = client.post(
        "/api/kb/drafts",
        json.dumps(
            {
                "kind": "create",
                "slug": f"vpn-fix-{uuid.uuid4().hex[:4]}",
                "title": "Reset VPN client",
                "body": "Restart the service.",
                "category": "network",
                "change_note": "From ticket",
            }
        ),
        content_type="application/json",
    )
    assert ok.status_code == 201
    draft_id = ok.json()["id"]

    submit = as_agent(manager_user, "submit_kb_draft").post(f"/api/kb/drafts/{draft_id}/submit")
    assert submit.status_code == 202
    action = AgentAction.objects.get(id=submit.json()["action_id"])
    assert (action.target_kind, action.target_ref) == ("kb_draft", str(draft_id))
