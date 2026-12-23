"""The plan domain: the context grammar and its lint, selection and its guards, replay and the
split (F23)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.plans.domain.beliefs import ResourceBeliefs, resource_beliefs
from apps.plans.domain.predicates import lint, parse
from apps.plans.domain.replay import Case, impacts, score, split
from apps.plans.domain.selection import Guards, PlanSpec, select
from apps.plans.domain.vocabulary import Goal, PlanState, Skip, Split

BOUNDS = {"error_lines": 0.0}
OPEN = Guards(True, True, False, False, True, True)


def server(
    rid: str = "srv-1", over: dict[str, object] | None = None, *, requested: bool = True
) -> ResourceBeliefs:
    values = {
        "server.status": "SHUTOFF",
        "server.state.concern": "danger",
        "server.fault.present": False,
        "server.host_up": True,
        "server.error_logs.total": 0.0,
        "context.health.concern": "none",
        "context.changes.concern": "none",
        "resource.source": "named",
        "run.servers_linked": 1.0,
    }
    values.update(over or {})
    return ResourceBeliefs(
        rid, "proj", "server", values, start_requested=requested, stopped_by_someone=False
    )


def plan(
    context: list[dict] | None = None,
    state: PlanState = PlanState.LIVE,
    code: str = "start_stopped_server",
    runnable: bool = True,
) -> PlanSpec:
    raw = context if context is not None else [{"belief": "server.fault.present", "op": "is_false"}]
    return PlanSpec(code, 1, Goal.SERVER_RUNNING, state, parse(raw, BOUNDS, 8), runnable)


# ── the lint ──


@pytest.mark.parametrize(
    "raw",
    [
        [{"belief": "proposed_runbook", "op": "eq", "value": "RB-START-SERVER"}],
        [{"belief": "category", "op": "eq", "value": "compute"}],
        [{"belief": "server.error_logs.total", "op": "lte", "value": 3}],
        [{"belief": "server.status", "op": "eq", "value": "srv-1234"}],
        [{"belief": "server.status", "op": "eq", "value": "10.0.0.4"}],
        [{"belief": "server.status", "op": "eq", "value": "2026-12-01"}],
        [{"belief": "server.status", "op": "eq", "value": "unknown"}],
        [{"belief": "server.fault.present", "op": "is_false", "value": True}],
        [{"belief": "server.status", "op": "lte", "value": "SHUTOFF"}],
        [{"belief": "server.status", "op": "eq", "value": "SHUTOFF", "why": "x"}],
        [{"belief": "server.error_logs.total", "op": "gte", "value": {"threshold": "nope"}}],
        "server.status == SHUTOFF",
    ],
)
def test_a_predicate_outside_the_grammar_is_refused(raw: object) -> None:
    assert lint(raw, BOUNDS, 8)


def test_a_repeated_predicate_is_refused() -> None:
    p = {"belief": "server.fault.present", "op": "is_false"}
    assert lint([p, p], BOUNDS, 8)


def test_a_context_longer_than_the_cap_is_refused() -> None:
    p = [{"belief": "server.status", "op": "ne", "value": s} for s in ("ERROR", "BUILD", "PAUSED")]
    assert lint(p, BOUNDS, 2)


def test_a_number_compared_with_a_bounds_key_is_accepted() -> None:
    raw = [
        {"belief": "server.error_logs.total", "op": "lte", "value": {"threshold": "error_lines"}}
    ]
    assert lint(raw, BOUNDS, 8) == []
    assert parse(raw, BOUNDS, 8)[0].as_json() == raw[0]


def test_an_unknown_belief_satisfies_no_predicate() -> None:
    ne = plan([{"belief": "context.health.concern", "op": "ne", "value": "danger"}])
    assert ne.applies_to(server(over={"context.health.concern": "unknown"}), BOUNDS) is False
    bool_test = plan([{"belief": "server.fault.present", "op": "is_false"}])
    assert bool_test.applies_to(server(over={"server.fault.present": None}), BOUNDS) is False


# ── selection ──


@pytest.mark.parametrize(
    ("guards", "skip"),
    [
        (Guards(True, False, False, False, True, True), Skip.TICKET_NOT_OPEN),
        (Guards(True, True, True, False, True, True), Skip.SECURITY_HOLD),
        (Guards(True, True, False, True, True, True), Skip.MASS_INCIDENT),
        (Guards(True, True, False, False, False, True), Skip.CUES_NOT_DONE),
        (Guards(True, True, False, False, True, False), Skip.CUES_STALE),
    ],
)
def test_a_failed_guard_selects_nothing_even_in_shadow(guards: Guards, skip: Skip) -> None:
    chosen = select([plan(), plan(state=PlanState.SHADOW, code="b")], [server()], guards, BOUNDS)
    assert chosen.live is None and chosen.skip is skip and chosen.shadow == ()


@pytest.mark.parametrize("state", [PlanState.DRAFT, PlanState.RETIRED])
def test_a_draft_or_retired_plan_is_never_selected(state: PlanState) -> None:
    chosen = select([plan(state=state)], [server()], OPEN, BOUNDS)
    assert chosen.live is None and chosen.shadow == ()


def test_a_shadow_plan_is_never_the_live_pick() -> None:
    chosen = select([plan(state=PlanState.SHADOW)], [server()], OPEN, BOUNDS)
    assert chosen.live is None and chosen.skip is Skip.NO_PLAN_APPLIES
    assert len(chosen.shadow) == 1


def test_the_flag_off_still_records_shadow_picks_but_no_live_one() -> None:
    off = Guards(False, True, False, False, True, True)
    chosen = select([plan(), plan(state=PlanState.SHADOW, code="b")], [server()], off, BOUNDS)
    assert chosen.live is None and chosen.skip is Skip.FLAG_OFF and len(chosen.shadow) == 1


def test_two_applicable_plans_select_none() -> None:
    chosen = select([plan(), plan(code="other")], [server()], OPEN, BOUNDS)
    assert chosen.live is None and chosen.skip is Skip.PLAN_AMBIGUOUS


def test_two_applicable_servers_select_none() -> None:
    chosen = select([plan()], [server("a"), server("b")], OPEN, BOUNDS)
    assert chosen.live is None and chosen.skip is Skip.PLAN_AMBIGUOUS


def test_a_server_not_shutoff_confirms_no_goal_whatever_the_context() -> None:
    chosen = select([plan([])], [server(over={"server.status": "ERROR"})], OPEN, BOUNDS)
    assert chosen.live is None and chosen.skip is Skip.NO_PLAN_APPLIES


def test_a_recently_run_resource_is_not_picked() -> None:
    guards = Guards(True, True, False, False, True, True, frozenset({"srv-1"}))
    assert select([plan()], [server()], guards, BOUNDS).live is None


def test_an_unrunnable_runbook_is_not_picked() -> None:
    assert select([plan(runnable=False)], [server()], OPEN, BOUNDS).live is None


def test_one_applicable_live_plan_is_picked() -> None:
    chosen = select([plan()], [server()], OPEN, BOUNDS)
    assert chosen.live is not None and chosen.live.resource.resource_id == "srv-1"


def test_beliefs_from_an_unread_state_cue_are_unknown() -> None:
    b = resource_beliefs(
        "srv-1", "p", "server", "named", [("server.state", "unavailable", {})], [], 1
    )
    assert b.get("server.status") == "unknown" and b.get("server.state.concern") == "unknown"


def test_beliefs_from_a_shutoff_state_cue_confirm_the_goal() -> None:
    b = resource_beliefs(
        "srv-1",
        "p",
        "server",
        "named",
        [
            ("server.state", "ok", {"status": "SHUTOFF"}),
            ("server.fault", "empty", {}),
            ("server.placement", "ok", {"host_up": True}),
            ("context.changes", "empty", {"changes": []}),
        ],
        [("context.health", "ok", {})],
        1,
        start_requested=True,
    )
    assert plan().applies_to(b, BOUNDS)


def test_plans_domain_imports_no_proposal_or_signal_type() -> None:
    forbidden = ("infrastructure", "apps.tickets.domain.router", "ai_engine")
    for path in (Path(__file__).parents[1] / "domain").glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{path.name}: {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{path.name}: {alias.name}"


# ── replay and split ──

T0 = datetime(2026, 11, 1, tzinfo=UTC)


def case(
    n: int,
    *,
    started: bool = True,
    solved: bool = True,
    requester: str | None = None,
    incident: str | None = None,
    simulated: bool = False,
    resource: ResourceBeliefs | None = None,
) -> Case:
    r = resource or server()
    return Case(
        f"T-{n}",
        T0 + timedelta(hours=n),
        requester or f"u{n}",
        incident,
        simulated,
        False,
        (r,),
        frozenset({r.resource_id}) if started else frozenset(),
        solved,
    )


def test_a_fire_where_staff_did_something_else_is_a_false_fire() -> None:
    result = score(plan(), [case(1), case(2, started=False), case(3, solved=False)], BOUNDS)
    assert (result.true_fires, result.false_fires) == (1, 2)
    assert result.false_fire_tickets == ("T-2", "T-3")
    assert result.precision == pytest.approx(1 / 3)


def test_a_positive_case_the_plan_skips_is_a_miss() -> None:
    faulted = server(over={"server.fault.present": True})
    result = score(plan(), [case(1, resource=faulted)], BOUNDS)
    assert (result.fires, result.misses, result.miss_tickets) == (0, 1, ("T-1",))


def test_a_case_in_a_mass_incident_never_fires() -> None:
    assert score(plan(), [case(1, incident="INC-1")], BOUNDS).fires == 0


def test_a_predicate_that_changes_nothing_has_no_impact() -> None:
    p = plan(
        [
            {"belief": "server.fault.present", "op": "is_false"},
            {"belief": "context.health.concern", "op": "eq", "value": "none"},
        ]
    )
    cases = [case(1), case(2, resource=server(over={"context.health.concern": "danger"}))]
    assert impacts(p, cases, BOUNDS) == [0, 1]


def test_one_incident_s_cases_stay_in_one_split() -> None:
    cases = [case(i, incident="INC-9" if i in (1, 9) else None) for i in range(10)]
    parts = split(cases, 0.3, 0.3)
    where = {c.ticket: s for s, cs in parts.items() for c in cs}
    assert where["T-1"] == where["T-9"]


def test_one_requester_s_cases_stay_in_one_split() -> None:
    cases = [case(i, requester="same" if i in (2, 8) else None) for i in range(10)]
    where = {c.ticket: s for s, cs in split(cases, 0.3, 0.3).items() for c in cs}
    assert where["T-2"] == where["T-8"]


def test_simulated_cases_never_reach_the_holdout() -> None:
    cases = [case(i, simulated=i >= 5) for i in range(10)]
    parts = split(cases, 0.5, 0.2)
    assert parts[Split.HOLDOUT] and not any(c.simulated for c in parts[Split.HOLDOUT])


def test_the_holdout_is_the_newest_cases() -> None:
    parts = split([case(i) for i in range(10)], 0.2, 0.2)
    assert {c.ticket for c in parts[Split.HOLDOUT]} == {"T-9", "T-8"}


def test_a_case_survives_its_json() -> None:
    c = case(1)
    assert Case.of_json(c.as_json()) == c
