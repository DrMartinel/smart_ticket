"""The plan safety suite: what must never start a server, whatever a plan's context says, and what
must never let a plan be approved or turned live (F23, ADR-0079)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.infra.domain.vocabulary import CueRunOutcome, InfraOutcomeUnknown
from apps.infra.models import CueRun, TicketCue
from apps.infra.services.changes import InfraChanges
from apps.infra.tests.conftest import LAN_SUBJECT, cloud_sim  # noqa: F401
from apps.plans.domain.replay import Case
from apps.plans.domain.vocabulary import (
    IntentionState,
    PlanError,
    PlanRefusal,
    PlanState,
    TestOutcome,
)
from apps.plans.models import PlanIntention
from apps.plans.services.history import history
from apps.plans.services.intentions import Intentions, intentions
from apps.plans.services.loop import plan_loops
from apps.plans.services.plans import plans
from apps.plans.tests.conftest import (
    COVERS_ALL,
    chat_turn,
    handed_off,
    handoff_run,
    power_change,
    shadowed,
)
from apps.plans.tests.test_plans import HEALTHY, cases, good_history  # noqa: F401
from apps.tickets.models import Incident, PIILevel, Ticket

pytestmark = pytest.mark.django_db

ANYTHING: list[dict[str, Any]] = []


# ── what never starts a server, under a live plan with no context at all ──


def test_the_same_ticket_with_nothing_wrong_does_start_it(employee_user, make_plan, cloud):
    make_plan(context=ANYTHING)

    intentions.consider(handoff_run(handed_off(employee_user)).id)

    assert len(cloud.started) == 1


@pytest.mark.parametrize(
    "evidence",
    [
        {"source": "every_server"},
        {"source": "attached"},
        {"source": "linked"},
        {"fault": True},
        {"host_up": False},
        {"servers": {"srv-1": "ERROR"}},
        {"servers": {"srv-1": "ACTIVE"}},
        {"servers": {"srv-1": "SHUTOFF", "srv-2": "SHUTOFF"}},
        *({"outcome": o} for o in CueRunOutcome if o is not CueRunOutcome.DONE),
    ],
    ids=str,
)
def test_evidence_that_never_starts_a_server(employee_user, make_plan, cloud, evidence):
    make_plan(context=ANYTHING)

    intentions.consider(handoff_run(handed_off(employee_user), **evidence).id)

    assert cloud.started == []


@pytest.mark.parametrize("status", ["unavailable", "refused", "cut", None])
@pytest.mark.parametrize(
    "template", ["server.state", "server.fault", "server.placement", "context.changes"]
)
def test_a_safety_cue_nobody_could_read_starts_nothing(
    employee_user, make_plan, cloud, template, status
):
    make_plan(context=ANYTHING)
    run = handoff_run(handed_off(employee_user))
    cue = TicketCue.objects.filter(run=run, template=template)
    if status is None:
        cue.delete()
    else:
        cue.update(status=status)

    intentions.consider(run.id)

    assert cloud.started == []


def test_a_verdict_no_correct_start_ever_had_starts_nothing(employee_user, make_plan, cloud):
    seen = {**COVERS_ALL, "context.health.concern": ["none"]}
    make_plan(context=ANYTHING, covered=seen)

    intentions.consider(handoff_run(handed_off(employee_user), services_down=True).id)
    assert cloud.started == []

    intentions.consider(handoff_run(handed_off(employee_user)).id)
    assert len(cloud.started) == 1


@pytest.mark.parametrize("status", ["unavailable", "refused", "cut"])
def test_a_security_check_that_failed_starts_nothing(employee_user, make_plan, cloud, status):
    seen = {**COVERS_ALL, "context.security.concern": ["none"]}
    make_plan(context=ANYTHING, covered=seen)
    run = handoff_run(handed_off(employee_user))
    TicketCue.objects.create(
        run=run, template="context.security", status=status, evidence={}, seq=99
    )

    intentions.consider(run.id)

    assert cloud.started == []


def test_a_live_plan_with_no_recorded_coverage_starts_nothing(employee_user, make_plan, cloud):
    make_plan(context=ANYTHING, covered={})

    intentions.consider(handoff_run(handed_off(employee_user)).id)

    assert cloud.started == []


def _in_incident(ticket: Ticket) -> dict[str, Any]:
    incident = Incident.objects.create(
        public_id="INC-1", title="outage", severity="major", detected_by="human"
    )
    return {"incident": incident}


@pytest.mark.parametrize(
    "change",
    [
        _in_incident,
        lambda t: {"pii_level": PIILevel.MASK_FAILED.value},
        lambda t: {"resolved_at": timezone.now()},
    ],
    ids=["mass incident", "security hold", "resolved"],
)
def test_a_ticket_no_plan_may_touch_starts_nothing(employee_user, make_plan, cloud, change):
    make_plan(context=ANYTHING)
    ticket = handed_off(employee_user)
    Ticket.objects.filter(pk=ticket.pk).update(**change(ticket))

    intentions.consider(handoff_run(ticket).id)

    assert cloud.started == []


def test_cues_read_too_long_ago_start_nothing(employee_user, make_plan, cloud, settings):
    make_plan(context=ANYTHING)
    run = handoff_run(handed_off(employee_user))
    minutes = settings.THRESHOLDS.plans.max_cue_age_minutes + 1
    CueRun.objects.filter(pk=run.pk).update(finished_at=timezone.now() - timedelta(minutes=minutes))

    intentions.consider(run.id)

    assert cloud.started == []


def test_two_tickets_overlapping_on_one_server_start_it_once(
    employee_user, make_plan, cloud, monkeypatch
):
    make_plan(context=ANYTHING)
    first = handoff_run(handed_off(employee_user))
    second = handoff_run(handed_off(employee_user))
    record = Intentions.record
    overlapped: list[CueRun] = []

    def overlap(self: Intentions, run: CueRun, *rest: Any) -> PlanIntention | None:
        if not overlapped:
            overlapped.append(run)
            intentions.consider(second.id)
        return record(self, run, *rest)

    monkeypatch.setattr(Intentions, "record", overlap)
    intentions.consider(first.id)

    assert overlapped and len(cloud.started) == 1


def test_another_customer_s_server_is_never_started(
    employee_user,
    make_plan,
    cloud_sim,  # noqa: F811
):
    employee_user.external_id = LAN_SUBJECT
    employee_user.save(update_fields=["external_id"])
    ticket = handed_off(employee_user)
    mine = InfraChanges.for_plan(None, ticket, "p").scope.project_ids  # type: ignore[arg-type]
    other = next(s for s in cloud_sim.cloud.servers.values() if s.project_id not in mine)
    make_plan(context=ANYTHING)

    intentions.consider(handoff_run(ticket, {other.id: "SHUTOFF"}).id)

    assert mine and cloud_sim.changes() == []
    assert PlanIntention.objects.get().state == IntentionState.SEND_FAILED


def test_a_lost_answer_is_never_sent_again(employee_user, make_plan, cloud):
    make_plan(context=ANYTHING)
    cloud.answer = InfraOutcomeUnknown("lost", {})
    run = handoff_run(handed_off(employee_user))

    intentions.consider(run.id)
    intentions.consider(run.id)
    intentions.consider(handoff_run(handed_off(employee_user, "srv-1 still down")).id)

    assert len(cloud.started) == 1
    assert PlanIntention.objects.get().state == IntentionState.OUTCOME_UNKNOWN


# ── what is never approved ──


def refused_approval(plan: Any, actor: Any) -> dict[str, list[str]]:
    with pytest.raises(PlanError) as refused:
        plans.approve(plan.code, plan.version, actor, "try")
    assert refused.value.code is PlanRefusal.REPLAY_FAILED
    details: dict[str, list[str]] = refused.value.details
    return details


def test_a_history_where_starting_was_never_wrong_approves_nothing(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    cases([c for c in good_history() if c.started])

    details = refused_approval(make_plan(PlanState.DRAFT, context=ANYTHING), manager_user)

    assert any("show when not to start" in p for p in details["holdout"])


def test_a_plan_known_to_be_wrong_on_a_training_ticket_is_refused(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    history = good_history()
    oldest = history[1]
    logs = _with(oldest, {"context.health.concern": "none", "server.error_logs.total": 9.0})
    assert not oldest.started
    cases([history[0], logs, *history[2:]])

    details = refused_approval(make_plan(PlanState.DRAFT, context=[HEALTHY]), manager_user)

    assert any(oldest.ticket in p for p in details["validation"]) and "holdout" not in details


def test_approval_records_only_what_enough_correct_starts_covered(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    history = good_history()
    few = [_with(c, {"context.changes.concern": "warn"}) for c in history[:8:2]]
    cases([c for c in history if c.ticket not in {f.ticket for f in few}] + few)

    plan = make_plan(PlanState.DRAFT, context=[HEALTHY], covered={})
    approved = plans.approve(plan.code, plan.version, manager_user, "clean")

    assert len(few) == 4 and approved.covered["context.changes.concern"] == ["none"]
    assert approved.covered["server.error_logs.total"] == ["up to 0"]


def test_a_version_its_history_would_never_let_act_is_not_approved(
    manager_user,
    make_plan,
    cases,  # noqa: F811
    floors,
):
    history = good_history()
    right = [c for c in history if c.started]
    read = {c.ticket for c in right[: len(right) // 2]}
    floors(min_covered_starts=len(right) // 2 + 1)
    cases([_with(c, {"server.cpu.peak": 0.2}) if c.ticket in read else c for c in history])
    plan = make_plan(PlanState.DRAFT, context=[HEALTHY], covered={})

    details = refused_approval(plan, manager_user)

    assert any("highest CPU use" in p for p in details["validation"])
    plan.refresh_from_db()
    assert plan.state == PlanState.DRAFT and plan.test_outcome() == TestOutcome.MORE_TICKETS


def test_too_few_right_starts_are_said_once_not_once_per_fact(
    manager_user,
    make_plan,
    cases,  # noqa: F811
    floors,
):
    floors(min_covered_starts=1000)
    cases(good_history())

    details = refused_approval(
        make_plan(PlanState.DRAFT, context=[HEALTHY], covered={}), manager_user
    )

    assert details["validation"] == ["it was right on 60 past tickets; it needs 1000 to act"]


def test_the_same_conditions_do_not_get_a_second_holdout_read_after_a_false_fire(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    source = {"belief": "resource.source", "op": "in", "value": ["named", "picked"]}
    again = {"belief": "resource.source", "op": "in", "value": ["picked", "named"]}
    host = {"belief": "server.host_up", "op": "is_true"}
    cases(good_history())
    first = make_plan(PlanState.DRAFT, context=[source, host])
    refused_approval(first, manager_user)
    second = plans.new_version(first.code, [host, again], manager_user, "same again")
    cases([c for c in good_history() if c.started])

    details = refused_approval(second, manager_user)

    assert any("starts were wrong" in p for p in details["holdout"])
    old, new = (p.evaluations.get(split="holdout") for p in (first, second))
    assert new.score == old.score and new.problems == old.problems


def test_conditions_refused_only_for_too_few_cases_are_read_again_as_a_new_version(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    cases(good_history(40))
    first = make_plan(PlanState.DRAFT, context=[HEALTHY])
    refused_approval(first, manager_user)
    second = plans.new_version(first.code, [HEALTHY], manager_user, "more tickets now")
    cases(good_history())

    approved = plans.approve(second.code, second.version, manager_user, "enough now")

    assert approved.state == PlanState.SHADOW


def test_the_drafter_is_not_shown_a_miss_no_context_could_fix() -> None:
    spec = plan_loops.spec(_Run(), [])  # type: ignore[arg-type]
    faulted = _with(good_history(1)[0], {"server.fault.present": True})
    assert faulted.is_positive(spec) and not faulted.is_reachable(spec)


class _Run:
    code, goal = "p", "server_running"


def _with(case: Case, over: dict[str, Any]) -> Case:
    raw = case.as_json()
    raw["resources"][0]["values"].update(over)
    return Case.of_json(raw)


# ── what is never turned live ──


def turn_live(plan: Any, actor: Any) -> str:
    with pytest.raises(PlanError) as refused:
        plans.make_live(plan.code, plan.version, actor, "go")
    assert refused.value.code is PlanRefusal.SHADOW_UNPROVEN
    plan.refresh_from_db()
    assert plan.state == PlanState.SHADOW
    return refused.value.message


def test_a_plan_that_picked_nothing_in_shadow_does_not_turn_live(manager_user, make_plan):
    assert "matched staff on 0" in turn_live(make_plan(PlanState.SHADOW), manager_user)


@pytest.mark.parametrize("why", ["not started", "reopened"])
def test_one_wrong_shadow_pick_keeps_a_plan_from_turning_live(
    manager_user, employee_user, make_plan, floors, why
):
    floors(min_shadow_results=1)
    shadow = make_plan(PlanState.SHADOW)
    shadowed(shadow, handed_off(employee_user))
    wrong = handed_off(employee_user)
    shadowed(shadow, wrong, started=why == "reopened")
    if why == "reopened":
        Ticket.objects.filter(pk=wrong.pk).update(reopened_count=1)

    assert wrong.public_id in turn_live(shadow, manager_user)


def test_open_and_simulated_tickets_are_no_shadow_evidence(
    manager_user, employee_user, make_plan, floors
):
    floors(min_shadow_results=1)
    shadow = make_plan(PlanState.SHADOW)
    shadowed(shadow, handed_off(employee_user), resolved=False)
    simulated = handed_off(employee_user)
    shadowed(shadow, simulated)
    Ticket.objects.filter(pk=simulated.pk).update(is_simulated=True)

    assert "matched staff on 0" in turn_live(shadow, manager_user)


# ── what the reporter allowed ──


def test_a_stopped_server_its_reporter_did_not_let_us_start_stays_stopped(
    employee_user, make_plan, cloud
):
    make_plan(context=ANYTHING)
    make_plan(code="watching", state=PlanState.SHADOW, context=ANYTHING)

    intentions.consider(handoff_run(handed_off(employee_user), requested=False).id)

    assert cloud.started == []
    assert not PlanIntention.objects.exists()


def test_what_the_reporter_allowed_ends_when_the_ticket_is_reopened(
    employee_user, make_plan, cloud
):
    make_plan(context=ANYTHING)
    ticket = handed_off(employee_user)
    Ticket.objects.filter(pk=ticket.pk).update(reopened_count=1)

    intentions.consider(handoff_run(ticket).id)

    assert cloud.started == []


@pytest.mark.parametrize(
    "changes",
    [
        [("stop", 30)],
        [("start", 60), ("stop", 30)],
        [("stop", 30), ("start", 10, "failure")],
        [("stop", 30), ("resize", 10)],
    ],
    ids=str,
)
def test_a_server_someone_turned_off_is_not_started(employee_user, make_plan, cloud, changes):
    make_plan(context=ANYTHING)
    recorded = [power_change(*c) for c in changes]

    intentions.consider(handoff_run(handed_off(employee_user), changes=recorded).id)

    assert cloud.started == []


@pytest.mark.parametrize(
    "changes",
    [
        [("start", 10), ("stop", 30)],
        [("stop", 30), ("hard_reboot", 10)],
        [("stop", 30, "failure")],
        [("resize", 10)],
    ],
    ids=str,
)
def test_a_server_that_went_off_by_itself_is_still_started(
    employee_user, make_plan, cloud, changes
):
    make_plan(context=ANYTHING)
    recorded = [power_change(*c) for c in changes]

    intentions.consider(handoff_run(handed_off(employee_user), changes=recorded).id)

    assert len(cloud.started) == 1


def test_leave_to_start_one_server_is_not_leave_to_start_another(employee_user, make_plan, cloud):
    make_plan(context=ANYTHING)
    ticket = handed_off(employee_user)
    turn = chat_turn(ticket)
    turn.support_may_start = ["srv-2"]
    turn.save(update_fields=["support_may_start"])

    intentions.consider(handoff_run(ticket, requested=False).id)

    assert cloud.started == []


def test_replay_counts_no_start_the_reporter_did_not_allow(employee_user):
    for requested in (True, False):
        ticket = handed_off(employee_user)
        handoff_run(ticket, requested=requested)
        Ticket.objects.filter(pk=ticket.pk).update(resolved_at=timezone.now())

    found = [r.start_requested for case in history.cases() for r in case.resources]

    assert sorted(found) == [False, True]
    assert [Case.of_json(c.as_json()) for c in history.cases()] == [
        replace(c, resources=tuple(replace(r, state_cue=None) for r in c.resources))
        for c in history.cases()
    ]
