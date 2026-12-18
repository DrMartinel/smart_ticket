"""The plan library: versions, the replay that gates approval, the shadow period, turning live,
the offline loop and the routes (F23)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from apps.itsm_mock.clients.executors import EXECUTORS, RunbookError, RunbookRefusal
from apps.itsm_mock.models import ExecutorKind
from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.replay import Case
from apps.plans.domain.vocabulary import Goal, LoopState, LoopStop, PlanRefusal, PlanState
from apps.plans.models import Plan, PlanEvaluation, PlanLoopRun
from apps.plans.services import plans as plans_module
from apps.plans.services.history import history
from apps.plans.services.loop import plan_loops
from apps.plans.services.plans import plans
from apps.plans.tests.conftest import FAULT_FREE

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 6, 1, tzinfo=UTC)


def server(fault: bool = False, status: str = "SHUTOFF") -> ResourceBeliefs:
    return ResourceBeliefs(
        "srv",
        "p",
        "server",
        {
            "server.status": status,
            "server.state.concern": "danger" if status != "ACTIVE" else "none",
            "server.fault.present": fault,
            "server.host_up": True,
            "server.error_logs.total": 0.0,
            "context.health.concern": "none",
            "context.changes.concern": "none",
            "resource.source": "named",
            "run.servers_linked": 1.0,
        },
    )


def case(n: int, *, fault: bool = False, started: bool = True) -> Case:
    return Case(
        f"T-{n}",
        T0 + timedelta(hours=n),
        f"u{n}",
        None,
        False,
        False,
        (server(fault),),
        frozenset({"srv"}) if started else frozenset(),
        True,
    )


def good_history(n: int = 60) -> list[Case]:
    """Faulted servers were never started by staff; healthy stopped ones always were."""
    return [case(i, fault=i % 2 == 1, started=i % 2 == 0) for i in range(n)]


@pytest.fixture
def cases(monkeypatch):
    def use(found: list[Case]) -> None:
        monkeypatch.setattr(history, "cases", lambda: found)

    return use


# ── writing versions ──


def test_a_context_naming_a_proposal_field_is_refused_at_save(manager_user, runbook):
    with pytest.raises(plans_module.PlanError) as refused:
        plans.create(
            "p1",
            Goal.SERVER_RUNNING,
            "RB-START-SERVER",
            [{"belief": "proposed_intent", "op": "eq", "value": "x"}],
            manager_user,
            "why",
        )
    assert refused.value.code is PlanRefusal.CONTEXT_INVALID


def test_a_plan_on_a_non_cloud_runbook_is_refused(manager_user, runbook):
    with pytest.raises(plans_module.PlanError) as refused:
        plans.create("p1", Goal.SERVER_RUNNING, "RB-RESET-PASSWORD", [], manager_user, "why")
    assert refused.value.code is PlanRefusal.RUNBOOK_INVALID


def test_a_change_without_a_reason_is_refused(manager_user, runbook):
    with pytest.raises(plans_module.PlanError) as refused:
        plans.create("p1", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user, "  ")
    assert refused.value.code is PlanRefusal.REASON_REQUIRED


def test_editing_a_live_plan_makes_a_draft_version_and_leaves_the_live_one(manager_user, make_plan):
    live = make_plan()

    draft = plans.new_version(live.code, [], manager_user, "loosen")

    live.refresh_from_db()
    assert live.state == PlanState.LIVE and draft.state == PlanState.DRAFT
    assert draft.version == live.version + 1


# ── approval ──


def test_approve_below_the_floor_is_refused_and_the_evaluation_kept(manager_user, make_plan, cases):
    cases(good_history())
    draft = make_plan(PlanState.DRAFT, context=[])

    with pytest.raises(plans_module.PlanError) as refused:
        plans.approve(draft.code, draft.version, manager_user, "try")

    assert refused.value.code is PlanRefusal.REPLAY_FAILED
    draft.refresh_from_db()
    assert draft.state == PlanState.DRAFT
    assert PlanEvaluation.objects.filter(plan=draft, passed=False).exists()


def test_the_holdout_is_replayed_once_per_version(manager_user, make_plan, cases):
    cases(good_history())
    draft = make_plan(PlanState.DRAFT, context=[])
    for _ in range(2):
        with pytest.raises(plans_module.PlanError):
            plans.approve(draft.code, draft.version, manager_user, "try")

    assert PlanEvaluation.objects.filter(plan=draft, split="holdout").count() == 1


def test_a_predicate_that_changes_too_few_cases_fails_approval(manager_user, make_plan, cases):
    cases(good_history())
    draft = make_plan(PlanState.DRAFT, context=FAULT_FREE)

    with pytest.raises(plans_module.PlanError) as refused:
        plans.approve(draft.code, draft.version, manager_user, "try")

    assert any("predicate 1" in p for p in refused.value.details["validation"])


def test_a_draft_clearing_every_floor_moves_to_shadow(manager_user, make_plan, cases):
    cases(good_history())
    draft = make_plan(
        PlanState.DRAFT, context=[{"belief": "server.fault.present", "op": "is_false"}]
    )

    approved = plans.approve(draft.code, draft.version, manager_user, "clean history")

    assert approved.state == PlanState.SHADOW and approved.shadow_started_at is not None


def test_the_person_who_started_the_loop_may_approve(manager_user, make_plan, cases):
    cases(good_history())
    run = PlanLoopRun.objects.create(
        code="start_stopped_server",
        goal="server_running",
        runbook=make_plan(PlanState.DRAFT).runbook,
        requested_by=manager_user,
    )
    draft = make_plan(
        PlanState.DRAFT, context=[{"belief": "server.fault.present", "op": "is_false"}], version=3
    )
    Plan.objects.filter(pk=draft.pk).update(loop_run=run)

    assert plans.approve(draft.code, 3, manager_user, "mine").state == PlanState.SHADOW


# ── turning live ──


def test_a_plan_cannot_turn_live_before_its_shadow_period_ends(manager_user, make_plan):
    shadow = make_plan(PlanState.SHADOW, shadow_days_ago=3)

    with pytest.raises(plans_module.PlanError) as refused:
        plans.make_live(shadow.code, shadow.version, manager_user, "go")

    assert refused.value.code is PlanRefusal.SHADOW_TOO_SHORT


def test_a_draft_cannot_turn_live(manager_user, make_plan):
    draft = make_plan(PlanState.DRAFT)

    with pytest.raises(plans_module.PlanError) as refused:
        plans.make_live(draft.code, draft.version, manager_user, "go")

    assert refused.value.code is PlanRefusal.NOT_SHADOW


def test_turning_a_version_live_retires_the_live_one(manager_user, make_plan):
    old = make_plan(PlanState.LIVE, version=2)
    new = make_plan(PlanState.SHADOW, version=3)

    plans.make_live(new.code, 3, manager_user, "better")

    old.refresh_from_db()
    assert old.state == PlanState.RETIRED
    assert Plan.objects.get(pk=new.pk).made_live_by == manager_user


def test_a_plan_on_an_unapproved_runbook_cannot_turn_live(manager_user, make_plan, runbook):
    shadow = make_plan(PlanState.SHADOW)
    runbook.approved_at = None
    runbook.save(update_fields=["approved_at"])

    with pytest.raises(plans_module.PlanError) as refused:
        plans.make_live(shadow.code, shadow.version, manager_user, "go")

    assert refused.value.code is PlanRefusal.RUNBOOK_INVALID


def test_a_person_who_cannot_change_the_cloud_cannot_turn_a_plan_live(security_user, make_plan):
    shadow = make_plan(PlanState.SHADOW)

    with pytest.raises(plans_module.PlanError) as refused:
        plans.make_live(shadow.code, shadow.version, security_user, "go")

    assert refused.value.code is PlanRefusal.CANNOT_OPERATE
    shadow.refresh_from_db()
    assert shadow.state == PlanState.SHADOW


def test_an_approved_cloud_runbook_is_never_offered_to_triage(runbook):
    from apps.tickets.services.pipeline import runnable_runbooks

    assert runbook.approved_at is not None
    assert runbook.code not in [r.code for r in runnable_runbooks()]


def test_a_cloud_runbook_cannot_be_run_by_a_person():
    with pytest.raises(RunbookError) as refused:
        EXECUTORS[ExecutorKind.INFRA].check_payload({"change": "start"}, {})
    assert refused.value.code is RunbookRefusal.PLAN_ONLY


# ── the offline loop ──


def loop_run(manager_user, base: list | None = None) -> PlanLoopRun:
    from apps.itsm_mock.models import Runbook

    return PlanLoopRun.objects.create(
        code="start_stopped_server",
        goal="server_running",
        runbook=Runbook.objects.get(code="RB-START-SERVER"),
        base_context=base or [],
        requested_by=manager_user,
        state=LoopState.RUNNING.value,
    )


@pytest.fixture
def drafter(serve_ai_engine):
    def use(*contexts: list) -> list[dict]:
        answers = list(contexts)
        seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            seen.append(body)
            context = answers.pop(0) if answers else []
            return httpx.Response(200, json={"proposed_context": context})

        serve_ai_engine(handler)
        return seen

    return use


def test_the_loop_keeps_a_revision_that_improves_validation(manager_user, runbook, drafter):
    seen = drafter([{"belief": "server.fault.present", "op": "is_false"}], [])
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.best_context == [{"belief": "server.fault.present", "op": "is_false"}]
    assert run.stop in (LoopStop.PERFECT, LoopStop.NO_GAIN)
    assert run.result_plan is not None and run.result_plan.state == PlanState.DRAFT
    assert seen[0]["failures"] and all(f["kind"] == "false_fire" for f in seen[0]["failures"])


def test_the_loop_stops_at_the_first_round_without_gain(manager_user, runbook, drafter):
    drafter([], [])
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.NO_GAIN and len(run.rounds) == 2


def test_the_loop_never_runs_past_its_round_cap(manager_user, runbook, drafter, settings):
    bad = [{"belief": "proposed_runbook", "op": "eq", "value": "x"}]
    drafter(*[bad] * 10)
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.ROUND_CAP
    assert len(run.rounds) == settings.THRESHOLDS.plans.max_rounds + 1
    assert all("lint" in r for r in run.rounds[1:])


def test_the_drafter_sees_only_training_failures_and_no_ticket(manager_user, runbook, drafter):
    from apps.plans.domain.replay import split
    from apps.plans.domain.vocabulary import Split

    seen = drafter([])
    history_cases = good_history()
    caps = plans_module.settings.THRESHOLDS.plans
    parts = split(history_cases, caps.holdout_fraction, caps.validation_fraction)
    train_false_fires = sum(not c.started for c in parts[Split.TRAIN])
    all_false_fires = sum(not c.started for c in history_cases)

    plan_loops.rounds(loop_run(manager_user), history_cases)

    shown = seen[0]["failures"]
    assert len(shown) == min(train_false_fires, caps.max_failures_shown) < all_false_fires
    assert "T-" not in json.dumps(shown)


def test_a_drafter_failure_stops_the_loop_with_the_base_context(
    manager_user, runbook, serve_ai_engine
):
    serve_ai_engine(lambda request: httpx.Response(502))
    run = loop_run(manager_user, base=[{"belief": "server.fault.present", "op": "is_false"}])

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.DRAFTER_FAILED
    assert run.best_context == [{"belief": "server.fault.present", "op": "is_false"}]


def test_too_few_cases_drafts_nothing_new(manager_user, runbook, drafter):
    seen = drafter()
    run = loop_run(manager_user)

    before = Plan.objects.count()

    plan_loops.rounds(run, [])

    assert run.stop == LoopStop.TOO_FEW_CASES and seen == []
    assert Plan.objects.count() == before and run.result_plan is None


def test_a_stale_loop_run_does_not_block_the_next(manager_user, runbook, settings):
    stale = loop_run(manager_user)
    minutes = settings.THRESHOLDS.plans.loop_timeout_minutes + 1
    PlanLoopRun.objects.filter(pk=stale.pk).update(
        created_at=datetime.now(UTC) - timedelta(minutes=minutes)
    )

    plan_loops.start(
        "start_stopped_server", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user
    )

    stale.refresh_from_db()
    assert stale.state == LoopState.FAILED and stale.error == "timed out"


def test_a_second_loop_while_one_runs_is_refused(manager_user, runbook):
    plan_loops.start(
        "start_stopped_server", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user
    )

    with pytest.raises(plans_module.PlanError) as refused:
        plan_loops.start(
            "start_stopped_server", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user
        )
    assert refused.value.code is PlanRefusal.LOOP_RUNNING


# ── routes ──


def test_a_requester_cannot_read_or_change_plans(api_as, employee_user):
    assert api_as(employee_user).get("/api/plans").status_code == 403
    reply = api_as(employee_user).post(
        "/api/plans/start_stopped_server/versions/1/approve",
        data={"reason": "x"},
        content_type="application/json",
    )
    assert reply.status_code == 403


def test_a_manager_lists_the_seeded_draft(api_as, manager_user):
    reply = api_as(manager_user).get("/api/plans")

    assert reply.status_code == 200
    seeded = [p for p in reply.json() if p["code"] == "start_stopped_server"]
    assert seeded and seeded[0]["state"] == "draft"


def test_an_invalid_context_is_a_422_naming_each_problem(api_as, manager_user):
    reply = api_as(manager_user).post(
        "/api/plans/start_stopped_server/versions",
        data={
            "context": [{"belief": "server.status", "op": "eq", "value": "10.0.0.4"}],
            "reason": "x",
        },
        content_type="application/json",
    )

    assert reply.status_code == 422
    assert reply.json()["code"] == PlanRefusal.CONTEXT_INVALID
    assert reply.json()["details"]


def test_the_catalog_lists_only_verified_beliefs(api_as, manager_user):
    reply = api_as(manager_user).get("/api/plans/catalog").json()

    assert "server.status" in [b["name"] for b in reply["beliefs"]]
    assert not any(b["name"].startswith("proposed_") for b in reply["beliefs"])
    assert reply["runbooks"] == ["RB-START-SERVER"]


def test_a_loop_run_failed_as_timed_out_writes_no_version_when_it_finishes(
    manager_user, runbook, drafter
):
    drafter([{"belief": "server.fault.present", "op": "is_false"}])
    run = loop_run(manager_user)
    PlanLoopRun.objects.filter(pk=run.pk).update(state=LoopState.FAILED.value, error="timed out")
    before = Plan.objects.count()

    plan_loops.rounds(run, good_history())

    assert Plan.objects.count() == before
    stored = PlanLoopRun.objects.get(pk=run.pk)
    assert stored.state == LoopState.FAILED and stored.error == "timed out"


def test_the_seeded_cloud_runbook_can_be_made_live_in_the_catalog(manager_user):
    from apps.itsm_mock.services.runbooks import runbooks

    runbook = runbooks.activate("RB-START-SERVER", manager_user)

    assert runbook.is_runnable()


def test_the_loop_prunes_a_predicate_that_changes_too_few_cases(manager_user, runbook, drafter):
    useful = {"belief": "server.fault.present", "op": "is_false"}
    idle = {"belief": "resource.source", "op": "eq", "value": "named"}
    drafter([useful, idle])
    run = loop_run(manager_user, base=[useful, idle])

    plan_loops.rounds(run, good_history())

    assert run.best_context == [useful]
    assert run.result_plan is not None and run.result_plan.context == [useful]
