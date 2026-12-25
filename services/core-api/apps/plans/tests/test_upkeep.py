"""What a plan does without being watched: stopping itself, telling its people when it needs a
decision, being tested again once there are more tickets, and the preview of a change (F23)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from typing import Any

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.notifications.models import Message
from apps.plans.domain.vocabulary import (
    Goal,
    IntentionMode,
    IntentionState,
    LiveBlocker,
    PlanRefusal,
    PlanState,
    TestOutcome,
)
from apps.plans.domain.replay import Case
from apps.plans.models import Plan, PlanEvaluation, PlanIntention
from apps.plans.services import plans as plans_module
from apps.plans.services.intentions import intentions
from apps.plans.services.plans import plans
from apps.plans.tasks import goal_sweep
from apps.plans.tests.conftest import FAULT_FREE, handed_off, handoff_run, shadowed
from apps.plans.tests.test_plans import HEALTHY, case, cases, good_history  # noqa: F401
from apps.tickets.domain.router import ReasonCode
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def readiness(api: Any) -> dict[str, Any]:
    """RB-START-SERVER's row of the readiness route."""
    rows = api.get("/api/plans/readiness").json()
    return next(r for r in rows if r["runbook"] == "RB-START-SERVER")


def start(plan: Plan, reporter, state: IntentionState = IntentionState.SENT) -> PlanIntention:
    """A live start of `plan` on a new ticket."""
    ticket = handed_off(reporter)
    return PlanIntention.objects.create(
        ticket=ticket,
        plan=plan,
        cue_run=handoff_run(ticket),
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=state.value,
    )


def fail(plan: Plan, reporter) -> None:
    plan.refresh_from_db()
    intentions.fail(start(plan, reporter), IntentionState.GOAL_NOT_REACHED, "still stopped")


# ── stopping itself ──


def test_a_live_plan_that_keeps_failing_goes_back_to_watching(
    employee_user, manager_user, make_plan, floors
):
    floors(max_failures_in_a_row=2)
    plan = make_plan()

    fail(plan, employee_user)
    plan.refresh_from_db()
    assert plan.state == PlanState.LIVE
    fail(plan, employee_user)

    plan.refresh_from_db()
    assert plan.state == PlanState.SHADOW and plan.paused_at is not None
    assert AuditLog.objects.filter(
        event="plan_paused", payload__reason=ReasonCode.RUNBOOK_PLAN_PAUSED.value
    ).exists()
    assert Message.objects.filter(event="plan.paused", user=manager_user).exists()


def test_a_success_between_failures_keeps_a_plan_live(employee_user, make_plan, floors):
    floors(max_failures_in_a_row=2)
    plan = make_plan()

    fail(plan, employee_user)
    start(plan, employee_user, IntentionState.SUCCEEDED)
    fail(plan, employee_user)

    plan.refresh_from_db()
    assert plan.state == PlanState.LIVE


def test_a_success_whose_ticket_was_reopened_counts_as_a_failure(employee_user, make_plan, floors):
    floors(max_failures_in_a_row=2)
    plan = make_plan()

    undone = start(plan, employee_user, IntentionState.SUCCEEDED)
    Ticket.objects.filter(pk=undone.ticket_id).update(reopened_count=1)
    fail(plan, employee_user)

    plan.refresh_from_db()
    assert plan.state == PlanState.SHADOW


def test_failures_before_a_plan_was_turned_live_again_do_not_stop_it(
    employee_user, make_plan, floors
):
    floors(max_failures_in_a_row=2)
    plan = make_plan()
    fail(plan, employee_user)
    Plan.objects.filter(pk=plan.pk).update(made_live_at=timezone.now())

    fail(plan, employee_user)

    plan.refresh_from_db()
    assert plan.state == PlanState.LIVE


def test_a_plan_that_stopped_itself_proves_itself_again_from_the_start(
    employee_user, manager_user, make_plan, floors
):
    floors(max_failures_in_a_row=1, min_shadow_results=1)
    plan = make_plan()
    shadowed(plan, handed_off(employee_user))
    PlanIntention.objects.update(created_at=timezone.now() - timedelta(days=1))

    fail(plan, employee_user)

    plan.refresh_from_db()
    record = plans.shadow_record(plan)
    assert record.right == 0
    assert {LiveBlocker.SHADOW_DAYS, LiveBlocker.FEW_MATCHES} <= set(plans.blockers(plan, record))
    with pytest.raises(plans_module.PlanError):
        plans.make_live(plan.code, plan.version, manager_user, "again")


def test_reopened_tickets_alone_send_a_plan_back_to_watching(employee_user, make_plan, floors):
    floors(max_failures_in_a_row=2)
    plan = make_plan()
    for _ in range(2):
        undone = start(plan, employee_user, IntentionState.SUCCEEDED)
        Ticket.objects.filter(pk=undone.ticket_id).update(reopened_count=1)

    goal_sweep()

    plan.refresh_from_db()
    assert plan.state == PlanState.SHADOW and plan.paused_at is not None


def test_a_plan_whose_person_left_stays_live_to_be_taken_over(
    employee_user, manager_user, make_plan, floors
):
    floors(max_failures_in_a_row=2)
    plan = make_plan()
    User.objects.filter(pk=plan.made_live_by_id).update(is_active=False)

    for _ in range(3):
        plan = Plan.objects.get(pk=plan.pk)
        intentions.act(start(plan, employee_user, IntentionState.PENDING))
    goal_sweep()

    assert PlanIntention.objects.filter(state=IntentionState.SEND_FAILED.value).count() == 3
    assert Plan.objects.get(pk=plan.pk).state == PlanState.LIVE


# ── telling its people ──


def test_a_version_that_finished_watching_tells_its_people_once(
    employee_user, manager_user, make_plan, floors
):
    floors(min_shadow_results=1)
    plan = make_plan(PlanState.SHADOW)
    assert plans.tell_progress() == 0
    shadowed(plan, handed_off(employee_user))

    assert plans.tell_progress() == 1
    assert plans.tell_progress() == 0

    told = Message.objects.filter(event="plan.progress", user=manager_user)
    assert told.count() == 1 and "ready to turn live" in told.get().body


def test_a_wrong_pick_while_watching_tells_its_people(employee_user, manager_user, make_plan):
    plan = make_plan(PlanState.SHADOW)
    shadowed(plan, handed_off(employee_user), started=False)

    assert plans.tell_progress() == 1
    assert "mistake" in Message.objects.get(event="plan.progress", user=manager_user).body


# ── testing again ──


def test_a_draft_short_of_tickets_can_be_tested_again_when_there_are_more(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    draft = make_plan(PlanState.DRAFT, context=[HEALTHY])
    cases(good_history(20))
    with pytest.raises(plans_module.PlanError):
        plans.approve(draft.code, draft.version, manager_user, "try")
    assert draft.test_outcome() is TestOutcome.MORE_TICKETS

    cases(good_history())
    plans.approve(draft.code, draft.version, manager_user, "try again")

    draft.refresh_from_db()
    assert draft.state == PlanState.SHADOW and draft.test_outcome() is TestOutcome.PASSED


def test_a_draft_that_made_a_mistake_keeps_its_final_test(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    draft = make_plan(PlanState.DRAFT, context=[])
    cases(good_history())
    with pytest.raises(plans_module.PlanError):
        plans.approve(draft.code, draft.version, manager_user, "try")
    final = PlanEvaluation.objects.get(plan=draft, split="holdout")

    with pytest.raises(plans_module.PlanError):
        plans.approve(draft.code, draft.version, manager_user, "try again")

    assert draft.test_outcome() is TestOutcome.FAILED
    assert PlanEvaluation.objects.get(plan=draft, split="holdout").pk == final.pk


def turned_off(n: int) -> Case:
    """A ticket staff fixed by starting a server its owner had turned off."""
    found = case(n)
    return replace(found, resources=(replace(found.resources[0], stopped_by_someone=True),))


def test_a_test_on_tickets_whose_servers_were_turned_off_asks_for_tickets(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    draft = make_plan(PlanState.DRAFT, context=[])
    cases([turned_off(i) for i in range(60)])

    with pytest.raises(plans_module.PlanError):
        plans.approve(draft.code, draft.version, manager_user, "try")

    assert draft.test_outcome() is TestOutcome.MORE_TICKETS


def test_conditions_that_match_nothing_they_could_have_still_fail(
    manager_user,
    make_plan,
    cases,  # noqa: F811
):
    never = {"belief": "context.health.concern", "op": "eq", "value": "warn"}
    draft = make_plan(PlanState.DRAFT, context=[never])
    cases(good_history())

    with pytest.raises(plans_module.PlanError):
        plans.approve(draft.code, draft.version, manager_user, "try")

    assert draft.test_outcome() is TestOutcome.FAILED


def test_readiness_counts_only_tickets_that_can_prove_a_plan(
    manager_user,
    api_as,
    cases,  # noqa: F811
):
    api = api_as(manager_user)
    cases([turned_off(i) for i in range(60)])
    before = readiness(api)
    cases(good_history())
    after = readiness(api)

    assert (before["tickets"], before["right"], before["wrong"]) == (60, 0, 0)
    assert not before["can_test"] and not before["can_suggest"]
    assert after["can_test"] and after["can_suggest"]


# ── previewing a change ──


def preview(api, context):
    return api.post(
        "/api/plans/preview",
        {"goal": "server_running", "runbook": "RB-START-SERVER", "context": context},
        content_type="application/json",
    )


def test_a_preview_counts_mistakes_stores_nothing_and_leaves_the_final_test_out(
    manager_user,
    api_as,
    runbook,
    cases,  # noqa: F811
):
    cases(good_history())
    api = api_as(manager_user)

    loose, tight = preview(api, []).json(), preview(api, [HEALTHY]).json()

    assert loose["wrong"] > 0 and loose["wrong_tickets"]
    assert tight["wrong"] == 0 and tight["right"] > 0
    assert tight["tickets"] < len(good_history())
    assert not PlanEvaluation.objects.exists()


def test_a_preview_names_a_condition_that_changes_nothing(
    manager_user,
    api_as,
    runbook,
    cases,  # noqa: F811
):
    cases(good_history())

    assert preview(api_as(manager_user), FAULT_FREE).json()["idle"] == [0]


def test_a_preview_of_a_context_that_does_not_read_says_why(manager_user, api_as, runbook):
    out = preview(api_as(manager_user), [{"belief": "nope", "op": "eq", "value": "x"}])

    assert out.status_code == 200 and out.json()["problems"]


# ── who a live plan acts for ──


def test_a_live_plan_whose_person_left_is_taken_over_and_acts_again(
    employee_user, manager_user, make_plan, cloud, django_user_model
):
    plan = make_plan()
    left = django_user_model.objects.create(username="left.mgr", role="manager", is_active=False)
    Plan.objects.filter(pk=plan.pk).update(made_live_by=left)
    assert plans.all()[0].cannot_act

    plans.take_over(plan.code, plan.version, manager_user, "they left")
    plan.refresh_from_db()

    assert plan.made_live_by == manager_user and plans.refusal(plan) is None
    assert AuditLog.objects.filter(event="plan_taken_over", payload__from="left.mgr").exists()


def test_a_plan_whose_person_can_still_act_is_not_taken_over(manager_user, make_plan):
    plan = make_plan()

    with pytest.raises(plans_module.PlanError) as refused:
        plans.take_over(plan.code, plan.version, manager_user, "mine now")
    assert refused.value.code == PlanRefusal.NOT_TAKEABLE


def test_a_second_live_plan_for_the_same_problem_is_refused(
    employee_user, manager_user, make_plan, floors
):
    floors(min_shadow_results=1)
    make_plan(code="other_start")
    watching = make_plan(PlanState.SHADOW)
    shadowed(watching, handed_off(employee_user))

    with pytest.raises(plans_module.PlanError) as refused:
        plans.make_live(watching.code, watching.version, manager_user, "go")
    assert refused.value.code == PlanRefusal.RIVAL_LIVE


def test_conditions_an_earlier_version_failed_with_show_as_failed(manager_user, make_plan, cases):  # noqa: F811
    cases(good_history())
    first = make_plan(PlanState.DRAFT, context=[HEALTHY])
    PlanEvaluation.objects.create(
        plan=first,
        split="holdout",
        score={"false_fires": 1},
        passed=False,
        problems=["1 of its 6 starts were wrong"],
    )
    second = make_plan(PlanState.DRAFT, context=[HEALTHY], version=3)

    with pytest.raises(plans_module.PlanError):
        plans.approve(second.code, second.version, manager_user, "again")

    assert second.test_outcome() == TestOutcome.FAILED


def test_a_condition_no_history_could_prove_asks_for_tickets(manager_user, make_plan, cases):  # noqa: F811
    cases([])
    draft = make_plan(PlanState.DRAFT, context=[HEALTHY])

    with pytest.raises(plans_module.PlanError) as refused:
        plans.approve(draft.code, draft.version, manager_user, "try")

    assert draft.test_outcome() == TestOutcome.MORE_TICKETS
    assert not any("remove it" in p for found in refused.value.details.values() for p in found)
    assert plans.preview(Goal.SERVER_RUNNING, draft.runbook.code, [HEALTHY]).idle == ()
