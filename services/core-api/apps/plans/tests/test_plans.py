"""The plan library: versions, the replay that gates approval, the shadow period, turning live,
the offline loop and the routes (F23)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.replay import Case, split
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    Goal,
    IntentionMode,
    IntentionState,
    LiveBlocker,
    LoopChoice,
    LoopState,
    LoopStop,
    PlanRefusal,
    PlanState,
    Split,
)
from apps.plans.models import Plan, PlanEvaluation, PlanIntention, PlanLoopRun
from apps.plans.services import plans as plans_module
from apps.plans.services.history import history
from apps.plans.services.loop import plan_loops
from apps.plans.services.plans import plans
from apps.plans.tasks import goal_sweep
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import Ticket
from apps.plans.tests.conftest import (
    FAULT_FREE,
    handed_off,
    handoff_run,
    shadowed,
    staff_started,
)

pytestmark = pytest.mark.django_db

HEALTHY = {"belief": "context.health.concern", "op": "eq", "value": "none"}
T0 = datetime(2026, 6, 1, tzinfo=UTC)


def server(unhealthy: bool = False, status: str = "SHUTOFF") -> ResourceBeliefs:
    return ResourceBeliefs(
        "srv",
        "p",
        "server",
        {
            "server.status": status,
            "server.state.concern": "danger" if status != "ACTIVE" else "none",
            "server.fault.present": False,
            "server.host_up": True,
            "server.error_logs.total": 0.0,
            "context.health.concern": "danger" if unhealthy else "none",
            "context.changes.concern": "none",
            "resource.source": "named",
            "run.servers_linked": 1.0,
        },
        stopped_by_someone=False,
    )


def case(n: int, *, unhealthy: bool = False, started: bool = True) -> Case:
    return Case(
        f"T-{n}",
        T0 + timedelta(hours=n),
        f"u{n}",
        None,
        False,
        False,
        (server(unhealthy),),
        frozenset({"srv"}) if started else frozenset(),
        True,
    )


def good_history(n: int = 120) -> list[Case]:
    """Staff never started a server while the cloud was unhealthy, and always did otherwise."""
    return [case(i, unhealthy=i % 2 == 1, started=i % 2 == 0) for i in range(n)]


@pytest.fixture
def cases(monkeypatch):
    def use(found: list[Case]) -> None:
        monkeypatch.setattr(history, "cases", lambda runbook: found)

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

    assert any("condition 1 " in p for p in refused.value.details["validation"])


def test_a_draft_clearing_every_floor_moves_to_shadow(manager_user, make_plan, cases):
    cases(good_history())
    draft = make_plan(PlanState.DRAFT, context=[HEALTHY])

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
    draft = make_plan(PlanState.DRAFT, context=[HEALTHY], version=3)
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


def test_turning_a_version_live_retires_the_live_one(
    manager_user, employee_user, make_plan, floors
):
    floors(min_shadow_results=1)
    old = make_plan(PlanState.LIVE, version=2)
    new = make_plan(PlanState.SHADOW, version=3)
    shadowed(new, handed_off(employee_user))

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


# ── the offline loop ──


def first_version() -> Plan:
    """Version 1 of the plan under test, in draft."""
    from apps.itsm_mock.models import Runbook

    return Plan.objects.get_or_create(
        code="start_stopped_server",
        version=1,
        defaults={
            "goal": "server_running",
            "runbook": Runbook.objects.get(code="RB-START-SERVER"),
            "context": [HEALTHY],
            "reason": "test",
        },
    )[0]


def loop_run(manager_user, base: list | None = None) -> PlanLoopRun:
    return PlanLoopRun.objects.create(
        code="start_stopped_server",
        goal="server_running",
        runbook=first_version().runbook,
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
    seen = drafter([HEALTHY], [])
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.best_context == [HEALTHY]
    assert run.stop in (LoopStop.PERFECT, LoopStop.NO_GAIN)
    assert seen[0]["failures"] and all(f["kind"] == "false_fire" for f in seen[0]["failures"])


def test_the_loop_stops_at_the_first_round_without_gain(manager_user, runbook, drafter):
    drafter([], [])
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.NO_GAIN and len(run.rounds) == 2


def test_the_loop_goes_on_while_a_training_ticket_would_still_be_acted_on_wrongly(
    manager_user, runbook, drafter
):
    changed = {"context.health.concern": "none", "context.changes.concern": "danger"}
    train = good_history()
    for i in range(1, 13, 2):
        resource = train[i].resources[0]
        train[i] = replace(
            train[i], resources=(replace(resource, values={**resource.values, **changed}),)
        )
    calm = {"belief": "context.changes.concern", "op": "eq", "value": "none"}
    drafter([HEALTHY], [HEALTHY, calm])
    run = loop_run(manager_user)

    plan_loops.rounds(run, train)

    assert run.best_context == [HEALTHY, calm] and run.stop == LoopStop.PERFECT


def test_the_loop_never_keeps_a_context_that_never_fires(manager_user, runbook, drafter):
    never = {"belief": "resource.source", "op": "eq", "value": "help_box"}
    drafter([never])
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.best_context == [] and run.stop == LoopStop.NO_GAIN


def test_the_loop_never_runs_past_its_round_cap(manager_user, runbook, drafter, settings):
    bad = [{"belief": "proposed_runbook", "op": "eq", "value": "x"}]
    drafter(*[bad] * 10)
    run = loop_run(manager_user)

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.ROUND_CAP
    assert len(run.rounds) == settings.THRESHOLDS.plans.max_rounds + 1
    assert all("lint" in r for r in run.rounds[1:])


def test_the_drafter_sees_only_training_cases_and_no_ticket(manager_user, runbook, drafter):
    seen = drafter([])
    history_cases = good_history()
    caps = plans_module.settings.THRESHOLDS.plans
    parts = split(history_cases, caps.holdout_fraction, caps.validation_fraction)
    train_false_fires = sum(not c.started for c in parts[Split.TRAIN])
    all_false_fires = sum(not c.started for c in history_cases)

    plan_loops.rounds(loop_run(manager_user), history_cases)

    shown = seen[0]["failures"]
    assert len(shown) == min(train_false_fires, caps.max_failures_shown) < all_false_fires
    right = seen[0]["successes"]
    assert sum(s["cases"] for s in right) == sum(bool(c.started) for c in parts[Split.TRAIN])
    assert "T-" not in json.dumps(shown + right)


CPU = {"belief": "server.cpu.peak", "op": "lte", "value": {"number": 0.9}}


def with_cpu(cases: list[Case], busy: int) -> list[Case]:
    """`cases` with a CPU reading, too high on `busy` of those staff left alone."""
    left = [c.ticket for c in cases if not c.started][:busy]
    return [
        replace(
            c,
            resources=(
                replace(
                    c.resources[0],
                    values={
                        **c.resources[0].values,
                        "server.cpu.peak": 0.99 if c.ticket in left else 0.1,
                        "context.health.concern": "danger"
                        if not c.started and c.ticket not in left
                        else "none",
                    },
                ),
            ),
        )
        for c in cases
    ]


def test_the_drafter_neither_sees_nor_changes_what_a_person_limited(manager_user, runbook, drafter):
    seen = drafter([HEALTHY])
    run = loop_run(manager_user)
    run.base_context = [CPU]

    plan_loops.rounds(run, with_cpu(good_history(), busy=20))

    assert run.best_context == [CPU, HEALTHY] and run.stop == LoopStop.PERFECT
    assert seen[0]["current_context"] == []
    assert "server.cpu" not in json.dumps(seen) and 'number": 0.9' not in json.dumps(seen)


LOGS = {"belief": "server.error_logs.total", "op": "lte"}
TYPED = {**LOGS, "value": {"number": 0}}
PRESET = {**LOGS, "value": {"threshold": "no_error_lines"}}


def with_logs(cases: list[Case]) -> list[Case]:
    """`cases` where a server staff left alone wrote error lines, and nothing else tells."""
    return [
        replace(
            c,
            resources=(
                replace(
                    c.resources[0],
                    values={
                        **c.resources[0].values,
                        "server.error_logs.total": 0.0 if c.started else 9.0,
                        "context.health.concern": "none",
                    },
                ),
            ),
        )
        for c in cases
    ]


def test_a_draft_that_repeats_a_person_s_limit_does_not_remove_it(manager_user, runbook, drafter):
    drafter([PRESET])
    run = loop_run(manager_user, base=[TYPED])

    plan_loops.rounds(run, with_logs(good_history()))

    assert run.best_context == [TYPED]
    assert run.rounds[-1]["context"] == [TYPED]


def test_of_two_conditions_that_say_the_same_one_is_kept(manager_user, runbook, drafter):
    drafter([])
    run = loop_run(manager_user, base=[PRESET, TYPED])

    plan_loops.rounds(run, with_logs(good_history()))

    assert run.best_context == [TYPED]


def test_a_plan_full_of_a_person_s_conditions_asks_for_no_draft(
    manager_user, runbook, drafter, floors
):
    seen = drafter([HEALTHY])
    floors(max_predicates=1)
    run = loop_run(manager_user, base=[CPU])

    plan_loops.rounds(run, with_cpu(good_history(), busy=20))

    assert run.stop == LoopStop.NO_ROOM and seen == [] and run.best_context == [CPU]


def test_a_limit_the_drafter_typed_is_refused(manager_user, runbook, drafter):
    drafter(*[[CPU]] * 5)
    run = loop_run(manager_user)

    plan_loops.rounds(run, with_cpu(good_history(), busy=20))

    assert run.best_context == []
    assert all("only a person" in r["lint"][0] for r in run.rounds[1:])


def test_a_preset_retyped_as_the_same_number_is_the_same_condition(manager_user, make_plan):
    logs = {"belief": "server.error_logs.total", "op": "lte"}
    preset = make_plan(
        context=[{**logs, "value": {"threshold": "no_error_lines"}}],
        version=2,
        state=PlanState.DRAFT,
    )
    typed = make_plan(context=[{**logs, "value": {"number": 0}}], version=3, state=PlanState.DRAFT)
    other = make_plan(context=[{**logs, "value": {"number": 1}}], version=4, state=PlanState.DRAFT)
    assert preset.conditions() == typed.conditions() != other.conditions()


def test_the_catalog_says_what_each_number_counts_and_that_only_counts_can_equal():
    found = {b["name"]: b for b in plans.catalog()["beliefs"]}
    assert found["server.cpu.peak"]["unit"] == "ratio"
    assert found["server.cpu.peak"]["ops"] == ["gte", "lte"]
    assert found["server.alerts.count"]["ops"] == ["eq", "gte", "lte"]
    assert found["context.health.concern"]["unit"] == ""


def test_the_catalog_says_how_far_back_each_fact_looks(settings):
    found = {b["name"]: b["lookback_minutes"] for b in plans.catalog()["beliefs"]}
    enrichment = settings.THRESHOLDS.enrichment
    assert found["server.cpu.peak"] == settings.THRESHOLDS.cues.lookback_minutes
    assert found["context.changes.concern"] == enrichment.changes_lookback_minutes
    assert found["context.history.tickets"] == enrichment.history_days * 24 * 60
    assert found["context.health.concern"] == 0


def test_the_drafter_is_shown_each_kind_of_correct_start_once_and_no_wrong_one(settings):
    def seen(i: int, source: str, *, started: bool = True) -> Case:
        found = case(i, unhealthy=False, started=started)
        resource = found.resources[0]
        values = {**resource.values, "resource.source": source}
        return replace(found, resources=(replace(resource, values=values),))

    train = [seen(i, "named") for i in range(3)]
    train += [seen(3, "picked"), seen(4, "help_box", started=False)]
    spec = PlanSpec("p", 0, Goal.SERVER_RUNNING, PlanState.DRAFT, (), True)

    found = plan_loops.successes(spec, train)
    assert [(s.cases, s.beliefs["resource.source"]) for s in found] == [(3, "named"), (1, "picked")]

    caps = settings.THRESHOLDS.plans.model_copy(update={"max_successes_shown": 1})
    settings.THRESHOLDS = settings.THRESHOLDS.model_copy(update={"plans": caps})
    assert [s.cases for s in plan_loops.successes(spec, train)] == [3]


def test_a_drafter_failure_stops_the_loop_with_the_base_context(
    manager_user, runbook, serve_ai_engine
):
    serve_ai_engine(lambda request: httpx.Response(502))
    run = loop_run(manager_user, base=[HEALTHY])

    plan_loops.rounds(run, good_history())

    assert run.stop == LoopStop.DRAFTER_FAILED
    assert run.best_context == [HEALTHY]


def test_too_few_cases_drafts_nothing_new(manager_user, runbook, drafter):
    seen = drafter()
    run = loop_run(manager_user)

    before = Plan.objects.count()

    plan_loops.rounds(run, [])

    assert run.stop == LoopStop.TOO_FEW_CASES and seen == []
    assert Plan.objects.count() == before and run.result_plan is None


def test_tickets_whose_servers_were_turned_off_draft_nothing(manager_user, runbook, drafter):
    seen = drafter()
    run = loop_run(manager_user, base=[HEALTHY])
    usable = good_history()
    unusable = [
        replace(c, resources=(replace(c.resources[0], stopped_by_someone=True),)) for c in usable
    ]
    before = Plan.objects.count()

    plan_loops.rounds(run, unusable)

    assert run.stop == LoopStop.TOO_FEW_CASES and seen == []
    assert Plan.objects.count() == before and run.best_context == [HEALTHY]


def waited(run: PlanLoopRun, minutes: int) -> PlanLoopRun:
    PlanLoopRun.objects.filter(pk=run.pk).update(
        state=LoopState.QUEUED.value, created_at=datetime.now(UTC) - timedelta(minutes=minutes)
    )
    run.refresh_from_db()
    return run


def test_a_run_that_waited_too_long_is_failed_not_run(manager_user, runbook, drafter, settings):
    seen = drafter([HEALTHY])
    run = waited(loop_run(manager_user), settings.THRESHOLDS.plans.loop_timeout_minutes + 1)

    plan_loops.execute(run.id)

    run.refresh_from_db()
    assert (run.state, run.error) == (LoopState.FAILED, "timed out") and seen == []


def test_the_sweep_fails_a_run_nobody_ever_picked_up(manager_user, runbook, settings):
    old = waited(loop_run(manager_user), settings.THRESHOLDS.plans.loop_timeout_minutes + 1)
    new = waited(loop_run(manager_user), 1)

    goal_sweep()

    old.refresh_from_db()
    new.refresh_from_db()
    assert (old.state, new.state) == (LoopState.FAILED, LoopState.QUEUED)


def test_a_run_no_worker_picks_up_shows_as_late(api_as, manager_user, runbook, settings):
    minutes = settings.THRESHOLDS.plans.loop_late_minutes
    waited(loop_run(manager_user), minutes + 1)
    assert [r["late"] for r in api_as(manager_user).get("/api/plans/loops").json()] == [True]
    PlanLoopRun.objects.update(state=LoopState.RUNNING.value)
    assert [r["late"] for r in api_as(manager_user).get("/api/plans/loops").json()] == [False]


def test_a_wrong_start_on_an_older_ticket_is_reported_as_a_mistake(
    api_as, manager_user, make_plan, cases
):
    history_cases = good_history()
    history_cases[0] = replace(history_cases[0], started=frozenset())
    cases(history_cases)
    plan = make_plan(PlanState.DRAFT, context=[HEALTHY], covered={})
    with pytest.raises(plans_module.PlanError):
        plans.approve(plan.code, plan.version, manager_user, "try")

    shown = api_as(manager_user).get("/api/plans").json()

    assert all(e["score"]["false_fires"] == 0 for e in shown[0]["evaluations"])
    assert shown[0]["made_mistake"] is True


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
    first_version()
    plan_loops.start(
        "start_stopped_server", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user
    )

    with pytest.raises(plans_module.PlanError) as refused:
        plan_loops.start(
            "start_stopped_server", Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user
        )
    assert refused.value.code is PlanRefusal.LOOP_RUNNING


# ── choosing a suggestion ──


def finished(manager_user, version: int | None = None) -> PlanLoopRun:
    run = loop_run(manager_user)
    if version is not None:
        run.base_plan = Plan.objects.get(code=run.code, version=version)
        run.save()
    plan_loops.rounds(run, good_history())
    run.refresh_from_db()
    return run


def test_a_finished_run_saves_no_version_until_someone_chooses(manager_user, runbook, drafter):
    drafter([HEALTHY])
    first_version()
    before = Plan.objects.count()

    run = finished(manager_user)

    assert run.has_suggestion() and run.result_plan is None
    assert Plan.objects.count() == before


def test_using_a_suggestion_saves_a_draft_and_never_more_than_a_draft(
    manager_user, runbook, drafter
):
    drafter([HEALTHY])
    run = plan_loops.choose(finished(manager_user).id, True, manager_user)

    plan = run.result_plan
    assert plan is not None and plan.context == [HEALTHY] and plan.loop_run == run
    assert plan.state == PlanState.DRAFT and plan.drafted_by == manager_user
    assert not plan.evaluations.exists()


def test_choosing_twice_makes_one_draft(manager_user, runbook, drafter):
    drafter([HEALTHY])
    run = finished(manager_user)
    before = Plan.objects.count()

    first = plan_loops.choose(run.id, True, manager_user)
    again = plan_loops.choose(run.id, True, manager_user)

    assert Plan.objects.count() == before + 1
    assert again.result_plan == first.result_plan


def test_keeping_mine_saves_no_version(manager_user, runbook, drafter):
    drafter([HEALTHY])
    run = finished(manager_user)
    before = Plan.objects.count()

    kept = plan_loops.choose(run.id, False, manager_user)

    assert kept.choice == LoopChoice.KEPT and kept.chosen_by == manager_user
    assert Plan.objects.count() == before


def test_a_run_on_an_outdated_plan_cannot_be_used(manager_user, runbook, drafter):
    drafter([HEALTHY])
    run = finished(manager_user)
    plans.new_version(run.code, [HEALTHY], manager_user, "edited meanwhile")

    with pytest.raises(plans_module.PlanError) as refused:
        plan_loops.choose(run.id, True, manager_user)

    assert refused.value.code is PlanRefusal.CHANGED
    run.refresh_from_db()
    assert run.choice == LoopChoice.NONE


@pytest.mark.parametrize("state", [LoopState.QUEUED, LoopState.RUNNING, LoopState.FAILED])
def test_an_unfinished_run_cannot_be_chosen(manager_user, runbook, state):
    run = loop_run(manager_user)
    PlanLoopRun.objects.filter(pk=run.pk).update(state=state.value, best_context=[HEALTHY])

    with pytest.raises(plans_module.PlanError) as refused:
        plan_loops.choose(run.id, True, manager_user)

    assert refused.value.code is PlanRefusal.LOOP_NOT_DONE


def test_a_run_that_found_nothing_better_has_nothing_to_use(manager_user, runbook, drafter):
    drafter([])

    with pytest.raises(plans_module.PlanError) as refused:
        plan_loops.choose(finished(manager_user).id, True, manager_user)

    assert refused.value.code is PlanRefusal.NO_SUGGESTION


def test_a_run_never_reads_the_holdout(manager_user, runbook, drafter, settings):
    caps = settings.THRESHOLDS.plans
    history_cases = good_history()
    parts = split(history_cases, caps.holdout_fraction, caps.validation_fraction)
    held = {c.ticket for c in parts[Split.HOLDOUT]}
    flipped = [replace(c, started=frozenset()) if c.ticket in held else c for c in history_cases]
    drafter([HEALTHY], [HEALTHY])
    seen, blind = loop_run(manager_user), loop_run(manager_user)

    plan_loops.rounds(seen, history_cases)
    plan_loops.rounds(blind, flipped)

    assert held and seen.rounds == blind.rounds and seen.best_context == blind.best_context


def test_attempts_are_stored_while_the_run_works(manager_user, runbook, serve_ai_engine):
    run = loop_run(manager_user)
    stored: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        now = PlanLoopRun.objects.get(pk=run.pk)
        stored.append((len(now.rounds), now.attempt()))
        return httpx.Response(200, json={"proposed_context": [{"belief": "x", "op": "eq"}]})

    serve_ai_engine(handler)
    plan_loops.rounds(run, good_history())

    assert stored[:2] == [(1, 1), (2, 2)]


def test_a_run_from_a_version_reads_that_version_s_conditions(manager_user, runbook):
    plan = first_version()

    run = plan_loops.start(
        plan.code, Goal.SERVER_RUNNING, "RB-START-SERVER", [], manager_user, plan.version
    )

    assert run.base_plan == plan and run.base_context == [HEALTHY]


def test_a_finished_run_shows_both_scores_and_what_changed(api_as, manager_user, runbook, drafter):
    drafter([HEALTHY])
    finished(manager_user, version=1)

    shown = api_as(manager_user).get("/api/plans/loops").json()[0]

    assert shown["yours"]["wrong"] > 0 and shown["suggested"]["wrong"] == 0
    assert (shown["added"], shown["removed"]) == ([HEALTHY], [])
    assert (shown["base_version"], shown["result_version"], shown["choice"]) == (1, None, "")


def test_a_requester_cannot_choose_a_suggestion(api_as, employee_user, manager_user, runbook):
    run = loop_run(manager_user)
    reply = api_as(employee_user).post(
        f"/api/plans/loops/{run.id}/choose",
        data={"use_suggested": True},
        content_type="application/json",
    )
    assert reply.status_code == 403


# ── routes ──


def test_a_requester_cannot_read_or_change_plans(api_as, employee_user):
    assert api_as(employee_user).get("/api/plans").status_code == 403
    reply = api_as(employee_user).post(
        "/api/plans/start_stopped_server/versions/1/approve",
        data={"reason": "x"},
        content_type="application/json",
    )
    assert reply.status_code == 403


def test_a_manager_lists_a_draft(api_as, manager_user):
    first_version()
    reply = api_as(manager_user).get("/api/plans")

    assert reply.status_code == 200
    assert [(p["code"], p["state"]) for p in reply.json()] == [("start_stopped_server", "draft")]


def test_an_invalid_context_is_a_422_naming_each_problem(api_as, manager_user):
    first_version()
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
    assert reply["runbooks"] == ["RB-REBOOT-SERVER", "RB-START-SERVER"]


def test_a_loop_run_failed_as_timed_out_writes_no_version_when_it_finishes(
    manager_user, runbook, drafter
):
    drafter([HEALTHY])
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
    useful = HEALTHY
    idle = {"belief": "resource.source", "op": "eq", "value": "named"}
    drafter([useful, idle])
    run = loop_run(manager_user, base=[useful, idle])

    plan_loops.rounds(run, good_history())

    assert run.best_context == [useful]
    assert run.removed() == [idle] and run.added() == []


# ── what the Plans page shows ──


def test_the_list_says_what_keeps_a_watching_version_from_turning_live(
    api_as, manager_user, employee_user, make_plan
):
    plan = make_plan(PlanState.SHADOW, code="watched", shadow_days_ago=1)
    shadowed(plan, handed_off(employee_user))
    shadowed(plan, handed_off(employee_user), started=False)
    listed = api_as(manager_user).get("/api/plans").json()
    row = next(p for p in listed if p["code"] == "watched")
    assert row["record"]["right"] == 1
    assert len(row["record"]["wrong_tickets"]) == 1
    assert LiveBlocker.SHADOW_DAYS.value in row["blockers"]
    assert LiveBlocker.WRONG_PICKS.value in row["blockers"]


def test_a_blocker_shown_is_one_turning_live_refuses(manager_user, make_plan):
    plan = make_plan(PlanState.SHADOW, code="young")
    shown = next(p for p in plans.all() if p.code == "young")
    assert shown.blockers == [LiveBlocker.FEW_MATCHES]
    with pytest.raises(plans_module.PlanError) as err:
        plans.make_live(plan.code, plan.version, manager_user, "ready")
    assert err.value.code == PlanRefusal.SHADOW_UNPROVEN


def test_the_catalog_says_when_automation_is_switched_off(api_as, manager_user):
    assert api_as(manager_user).get("/api/plans/catalog").json()["automation_on"] is True
    flags_off(FlagBranch.RUNBOOK_AUTO)
    assert api_as(manager_user).get("/api/plans/catalog").json()["automation_on"] is False


def test_many_watching_picks_do_not_hide_a_failed_start(manager_user, employee_user, make_plan):
    ticket = handed_off(employee_user)
    live = make_plan(code="acts")
    failed = PlanIntention.objects.create(
        ticket=ticket,
        plan=live,
        cue_run=handoff_run(ticket),
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=IntentionState.SEND_FAILED.value,
    )
    watching = make_plan(PlanState.SHADOW, code="watches")
    for _ in range(3):
        shadowed(watching, handed_off(employee_user))
    assert failed in plans.intentions(1)


def test_each_recent_pick_says_what_staff_did_and_agrees_with_the_record(employee_user, make_plan):
    plan = make_plan(state=PlanState.SHADOW)
    same = handed_off(employee_user)
    shadowed(plan, same)
    not_started = handed_off(employee_user)
    shadowed(plan, not_started, started=False)
    reopened = handed_off(employee_user)
    shadowed(plan, reopened)
    Ticket.objects.filter(pk=reopened.pk).update(reopened_count=1)
    another_way = handed_off(employee_user)
    staff_started(another_way, "srv-1")
    shadowed(plan, another_way, started=False)
    waiting = handed_off(employee_user)
    shadowed(plan, waiting, started=False, resolved=False)

    picks = {p.ticket: p.staff for p in plans.shadow_picks(plan, 10)}
    record = plans.shadow_record(plan)

    assert picks == {
        same.public_id: "same",
        not_started.public_id: "not_started",
        reopened.public_id: "reopened",
        another_way.public_id: "another_way",
        waiting.public_id: "waiting",
    }
    assert record.right == 1
    assert record.wrong_tickets == sorted([not_started.public_id, reopened.public_id])


def test_a_simulated_ticket_is_not_among_the_recent_picks(employee_user, make_plan):
    plan = make_plan(state=PlanState.SHADOW)
    ticket = handed_off(employee_user)
    shadowed(plan, ticket)
    Ticket.objects.filter(pk=ticket.pk).update(is_simulated=True)

    assert plans.shadow_picks(plan, 10) == []
