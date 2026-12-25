"""A runbook's first plan, drafted from the tickets its runs fixed (F23, ADR-0083)."""

from __future__ import annotations

import importlib
from dataclasses import replace

from typing import Any

import pytest
from django.apps import apps

from apps.plans.domain.vocabulary import (
    IntentionMode,
    LoopState,
    LoopStop,
    PlanRefusal,
    PlanState,
    Split,
)
from apps.plans.models import Plan, PlanEvaluation, PlanIntention, PlanLoopRun
from apps.plans.services.loop import plan_loops
from apps.plans.services.plans import PlanError
from apps.plans.tests.conftest import handed_off, handoff_run
from apps.plans.tests.test_plans import (  # noqa: F401
    HEALTHY,
    case,
    cases,
    drafter,
    first_version,
    good_history,
)

pytestmark = pytest.mark.django_db


def readiness(api: Any) -> dict[str, Any]:
    """RB-START-SERVER's row of the readiness route."""
    rows = api.get("/api/plans/readiness").json()
    return next(r for r in rows if r["runbook"] == "RB-START-SERVER")


RUNBOOK = "RB-START-SERVER"


def running(user) -> PlanLoopRun:
    run = plan_loops.draft(RUNBOOK, user)
    PlanLoopRun.objects.filter(pk=run.pk).update(state=LoopState.RUNNING.value)
    return run


def post(api, runbook: str = RUNBOOK):
    return api.post(
        "/api/plans/loops/draft", data={"runbook": runbook}, content_type="application/json"
    )


def test_no_plan_is_seeded():
    assert not Plan.objects.exists()


def test_a_runbook_short_of_runs_shows_its_count_and_drafts_nothing(
    api_as,
    manager_user,
    cases,  # noqa: F811
    floors,
):
    floors(min_runs_to_draft=25)
    cases([*(case(i) for i in range(24)), replace(case(24), simulated=True)])
    api = api_as(manager_user)

    ready = readiness(api)
    reply = post(api)

    assert (ready["runs"], ready["runs_needed"], ready["can_draft"]) == (24, 25, False)
    assert reply.status_code == 409 and reply.json()["code"] == PlanRefusal.FEW_RUNS
    assert not PlanLoopRun.objects.exists()


def test_a_first_draft_starts_from_no_conditions_and_keeps_its_tickets(
    api_as,
    manager_user,
    cases,  # noqa: F811
    drafter,  # noqa: F811
):
    found = good_history()
    cases(found)
    drafter([HEALTHY])
    api = api_as(manager_user)
    assert readiness(api)["can_draft"]

    reply = post(api)
    run = PlanLoopRun.objects.get(pk=reply.json()["id"])
    plan_loops.execute(run.id)

    run.refresh_from_db()
    plan = run.result_plan
    assert reply.status_code == 201 and run.base_context == []
    assert plan is not None and (plan.code, plan.version) == ("start_server", 1)
    assert plan.state == PlanState.DRAFT and plan.context == [HEALTHY]
    held = run.dataset_counts[Split.HOLDOUT.value]
    fixed = [c.ticket for c in found if c.started]
    assert run.source_tickets and set(run.source_tickets) <= set(fixed)
    assert len(run.source_tickets) >= len(fixed) - held
    assert api.get("/api/plans/loops").json()[0]["source_tickets"] == run.source_tickets
    assert not readiness(api)["can_draft"]


def test_a_runbook_with_a_plan_or_no_goal_drafts_none(
    manager_user,
    cases,  # noqa: F811
):
    cases(good_history())
    with pytest.raises(PlanError) as no_goal:
        plan_loops.draft("RB-UNLOCK-ACCOUNT", manager_user)
    first_version()
    with pytest.raises(PlanError) as has_plan:
        plan_loops.draft(RUNBOOK, manager_user)

    assert no_goal.value.code is PlanRefusal.RUNBOOK_INVALID
    assert has_plan.value.code is PlanRefusal.EXISTS


def test_a_second_press_while_a_draft_runs_is_refused(
    manager_user,
    cases,  # noqa: F811
):
    cases(good_history())
    plan_loops.draft(RUNBOOK, manager_user)

    with pytest.raises(PlanError) as refused:
        plan_loops.draft(RUNBOOK, manager_user)

    assert refused.value.code is PlanRefusal.LOOP_RUNNING


def test_a_requester_cannot_ask_for_a_draft(api_as, employee_user):
    assert post(api_as(employee_user)).status_code == 403


def test_a_first_draft_short_of_tickets_saves_no_plan(
    manager_user,
    cases,  # noqa: F811
):
    cases(good_history())
    run = running(manager_user)

    plan_loops.rounds(run, [])

    run.refresh_from_db()
    assert run.stop == LoopStop.TOO_FEW_CASES and not Plan.objects.exists()


def test_a_first_draft_the_ai_never_answered_saves_no_plan(
    manager_user,
    cases,  # noqa: F811
    serve_ai_engine,
):
    import httpx

    cases(good_history())
    run = running(manager_user)
    serve_ai_engine(lambda request: httpx.Response(500))

    plan_loops.rounds(run, good_history())

    run.refresh_from_db()
    assert run.stop == LoopStop.DRAFTER_FAILED and not Plan.objects.exists()


# ── the seeded plan ──


def seeded() -> Plan:
    plan = first_version()
    plan.reason = "seeded with F23"
    plan.save(update_fields=["reason"])
    return plan


def delete_unused_seed() -> None:
    importlib.import_module("apps.plans.migrations.0009_delete_unused_seed").forward(apps, None)


def test_an_untouched_seed_is_deleted():
    seeded()

    delete_unused_seed()

    assert not Plan.objects.exists()


@pytest.mark.parametrize("used", ["tested", "changed", "improved", "watched", "retired"])
def test_a_seed_someone_used_is_kept(used, manager_user, employee_user):
    plan = seeded()
    if used == "tested":
        PlanEvaluation.objects.create(plan=plan, split="holdout", score={}, passed=False)
    elif used == "changed":
        Plan.objects.create(
            code=plan.code, version=2, goal=plan.goal, runbook=plan.runbook, context=[], reason="x"
        )
    elif used == "improved":
        PlanLoopRun.objects.create(
            code=plan.code, goal=plan.goal, runbook=plan.runbook, requested_by=manager_user
        )
    elif used == "watched":
        ticket = handed_off(employee_user)
        PlanIntention.objects.create(
            ticket=ticket,
            plan=plan,
            cue_run=handoff_run(ticket),
            resource_id="srv-1",
            project_id="proj-1",
            mode=IntentionMode.SHADOW.value,
            state="shadow",
        )
    else:
        Plan.objects.filter(pk=plan.pk).update(state=PlanState.RETIRED.value)

    delete_unused_seed()

    assert Plan.objects.filter(pk=plan.pk).exists()
