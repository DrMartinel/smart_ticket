"""Tickets handed off with stored cue runs, plans in each state, and a recorded cloud (F23)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.infra import tasks as infra_tasks
from apps.infra.domain.changes import InfraChange
from apps.infra.domain.vocabulary import CueRunOutcome, InfraOutcomeUnknown
from apps.infra.models import CueRun, TicketCue, TicketResource
from apps.infra.services import changes as changes_service
from apps.infra.tests.test_cues import opened
from apps.itsm_mock.models import ExecutionState, Runbook, RunbookExecution
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.lifecycle.models import Transfer
from apps.lifecycle.services.engine import lifecycle
from apps.notifications import tasks as notification_tasks
from apps.plans import tasks as plan_tasks
from apps.plans.domain.beliefs import BELIEFS, UNKNOWN
from apps.plans.domain.vocabulary import Goal, IntentionMode, IntentionState, PlanState
from apps.plans.models import Plan, PlanIntention
from apps.tickets.models import Ticket

FAULT_FREE = [
    {"belief": "server.fault.present", "op": "is_false"},
    {"belief": "context.health.concern", "op": "eq", "value": "none"},
]


# Every kind of value a belief takes, so a plan under test is held back by its context alone.
_NUMBERS = ["unread", "read", "up to 0", "up to 1", "above every bound"]
COVERS_ALL = {
    name: [*(v for v in spec.values if v != UNKNOWN), "true", "false", *_NUMBERS]
    for name, spec in BELIEFS.items()
}


@dataclass
class Cloud:
    """Records each change a plan sends, and answers it with `answer`."""

    started: list[tuple[str, str, str]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    answer: Exception | None = None


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Cloud:
    sent = Cloud()

    class Fake:
        def __init__(self, caller: Any, ticket: Ticket, plan: str) -> None:
            self.caller, self.ticket, self.plan = caller, ticket, plan

        def server_action(self, kind: InfraChange, server_id: str, public_id: str | None) -> None:
            sent.changes.append(kind.value)
            sent.started.append((server_id, self.caller.user.username, self.plan))
            if sent.answer is not None:
                raise sent.answer

    monkeypatch.setattr(
        changes_service.InfraChanges,
        "for_plan",
        classmethod(lambda cls, caller, ticket, plan: Fake(caller, ticket, plan)),
    )
    return sent


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No task reaches the broker: cue collection is skipped, plan tasks run at once."""
    monkeypatch.setattr(infra_tasks.ticket_cues, "delay", lambda *a: None)
    monkeypatch.setattr(infra_tasks.plan_recheck_cues, "delay", lambda *a: None)
    monkeypatch.setattr(notification_tasks.dispatch, "delay", lambda *a: None)
    monkeypatch.setattr(
        plan_tasks.consider, "delay", lambda r: plan_tasks.consider.apply(args=(r,))
    )
    monkeypatch.setattr(plan_tasks.check_goal, "apply_async", lambda args, countdown: None)
    monkeypatch.setattr(plan_tasks.run_loop, "delay", lambda *a: None)


def handed_off(reporter: User, subject: str = "srv-web-01 is down") -> Ticket:
    ticket = opened(reporter, subject)
    with TestCase.captureOnCommitCallbacks(execute=True):
        lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)
    ticket.refresh_from_db()
    return ticket


def handoff_run(
    ticket: Ticket,
    servers: dict[str, str] | None = None,
    *,
    fault: bool = False,
    host_up: bool = True,
    health: str = "ok",
    services_down: bool = False,
    outcome: CueRunOutcome = CueRunOutcome.DONE,
    source: str = "named",
    power: str | None = None,
) -> CueRun:
    """A finished handoff run linking `servers` (id → Nova status) with their state cues; each was
    last turned on or off by `power`."""
    transfer = Transfer.objects.filter(ticket=ticket).order_by("-created_at").first()
    run = CueRun.objects.create(
        ticket=ticket, transfer=transfer, outcome=outcome.value, finished_at=timezone.now()
    )
    seq = 0
    for i, (sid, status) in enumerate((servers or {"srv-1": "SHUTOFF"}).items()):
        res = TicketResource.objects.create(
            run=run,
            seq=i,
            project_id="proj-1",
            kind="server",
            resource_id=sid,
            name=sid,
            source=source,
        )
        TicketCue.objects.create(
            run=run,
            resource=res,
            seq=seq,
            template="server.state",
            status="ok",
            summary=f"{sid} is {status}",
            evidence={"status": status},
        )
        seq += 1
        TicketCue.objects.create(
            run=run,
            resource=res,
            seq=seq,
            template="server.fault",
            status="ok" if fault else "empty",
            summary="fault",
            evidence={},
        )
        seq += 1
        TicketCue.objects.create(
            run=run,
            resource=res,
            seq=seq,
            template="server.placement",
            status="ok",
            summary="placement",
            evidence={"host_up": host_up},
        )
        seq += 1
        TicketCue.objects.create(
            run=run,
            resource=res,
            seq=seq,
            template="server.power",
            status="ok" if power else "empty",
            summary="power",
            evidence={"action": power} if power else {},
        )
        seq += 1
    TicketCue.objects.create(
        run=run,
        seq=seq,
        template="context.health",
        status=health,
        summary="health",
        evidence={"down": ["nova-compute"]} if services_down else {},
    )
    return run


def recheck_run(source: CueRun, status: str | None, change: str | None) -> CueRun:
    """A finished system re-check of `source` whose server.state cue reads `status`."""
    run = CueRun.objects.create(
        ticket=source.ticket,
        rechecks=source,
        outcome=CueRunOutcome.DONE.value,
        finished_at=timezone.now(),
    )
    old = source.resources.order_by("seq").first()
    assert old is not None
    res = TicketResource.objects.create(
        run=run,
        seq=0,
        project_id=old.project_id,
        kind="server",
        resource_id=old.resource_id,
        name=old.name,
        source=old.source,
    )
    if status is not None:
        TicketCue.objects.create(
            run=run,
            resource=res,
            seq=0,
            template="server.state",
            status="ok",
            summary=f"{old.resource_id} is {status}",
            evidence={"status": status},
            change=change,
        )
    return run


@pytest.fixture
def floors(settings: Any, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Sets `plans:` thresholds for one test."""

    def use(**values: int) -> None:
        for name, value in values.items():
            monkeypatch.setattr(settings.THRESHOLDS.plans, name, value)

    return use


def staff_started(
    ticket: Ticket, server_id: str, actor_type: str = "human", change: str = "start"
) -> None:
    AuditLog.objects.record(
        "infra_change",
        actor_type=actor_type,
        ticket_id=ticket.id,
        payload={"change": change, "target_id": server_id, "outcome": "done"},
    )


def staff_ran(
    ticket: Ticket,
    server_id: str,
    state: ExecutionState = ExecutionState.SUCCEEDED,
    code: str = "RB-START-SERVER",
) -> None:
    """A person's run of runbook `code` on `server_id` from the ticket, with its audited change once sent."""
    person, _ = User.objects.get_or_create(username="staff-runner")
    RunbookExecution.objects.create(
        ticket=ticket,
        runbook=Runbook.objects.get(code=code),
        runbook_code=code,
        payload={"server_id": server_id},
        executed_payload={"server_id": server_id},
        executed_by=person,
        state=state.value,
    )
    if state is ExecutionState.FAILED:
        return
    AuditLog.objects.record(
        "infra_change",
        actor_type="human",
        ticket_id=ticket.id,
        payload={
            "change": Runbook.objects.get(code=code).config["change"],
            "target_id": server_id,
            "outcome": "done" if state is ExecutionState.SUCCEEDED else "unknown",
            "runbook": code,
        },
    )


def shadowed(plan: Plan, ticket: Ticket, *, started: bool = True, resolved: bool = True) -> None:
    """A shadow pick of `plan` on `ticket`'s srv-1, and whether staff ran the runbook on it."""
    run = handoff_run(ticket)
    PlanIntention.objects.create(
        ticket=ticket,
        plan=plan,
        cue_run=run,
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.SHADOW.value,
        state=IntentionState.SHADOW.value,
    )
    if started:
        staff_ran(ticket, "srv-1")
    if resolved:
        Ticket.objects.filter(pk=ticket.pk).update(resolved_at=timezone.now())


@pytest.fixture
def runbook() -> Runbook:
    rb = Runbook.objects.get(code="RB-START-SERVER")
    rb.approved_at = timezone.now()
    rb.save(update_fields=["approved_at"])
    return rb


@pytest.fixture
def make_plan(runbook: Runbook, manager_user: User) -> Callable[..., Plan]:
    def make(
        state: PlanState = PlanState.LIVE,
        context: list[dict[str, Any]] | None = None,
        code: str = "start_stopped_server",
        version: int = 2,
        shadow_days_ago: int = 15,
        covered: dict[str, list[str]] | None = None,
        goal: Goal = Goal.SERVER_RUNNING,
    ) -> Plan:
        now = timezone.now()
        return Plan.objects.create(
            code=code,
            version=version,
            goal=goal.value,
            runbook=runbook
            if goal is Goal.SERVER_RUNNING
            else Runbook.objects.get(code="RB-REBOOT-SERVER"),
            context=FAULT_FREE if context is None else context,
            covered=COVERS_ALL if covered is None else covered,
            state=state.value,
            reason="test",
            approved_by=manager_user if state is not PlanState.DRAFT else None,
            approved_at=now if state is not PlanState.DRAFT else None,
            shadow_started_at=(
                now - timedelta(days=shadow_days_ago) if state is not PlanState.DRAFT else None
            ),
            made_live_by=manager_user if state is PlanState.LIVE else None,
            made_live_at=now if state is PlanState.LIVE else None,
        )

    return make


__all__ = ["InfraOutcomeUnknown"]
