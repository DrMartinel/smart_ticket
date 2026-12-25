"""The plan domain: the context grammar and its lint, selection and its guards, replay and the
split (F23)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.plans.domain.beliefs import BELIEFS, ResourceBeliefs, resource_beliefs
from apps.plans.domain.coverage import coverage_of, is_covered
from apps.plans.domain.predicates import is_by_hand, lint, meaning_of, parse
from apps.plans.domain.replay import Case, impacts, score, split
from apps.plans.domain.selection import Guards, PlanSpec, select
from apps.plans.domain.vocabulary import Goal, PlanState, Skip, Split

BOUNDS = {"error_lines": 0.0}
OPEN = Guards(True, True, False, False, True, True, True)


def server(rid: str = "srv-1", over: dict[str, object] | None = None) -> ResourceBeliefs:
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
    return ResourceBeliefs(rid, "proj", "server", values, stopped_by_someone=False)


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


def number(belief: str, op: str, value: object) -> dict[str, object]:
    return {"belief": belief, "op": op, "value": {"number": value}}


def test_a_typed_limit_is_accepted_and_kept_as_typed() -> None:
    raw = [
        number("server.cpu.peak", "lte", 0.9),
        number("server.alerts.count", "eq", 0),
        number("server.minutes_since_change", "gte", 10),
    ]
    assert lint(raw, BOUNDS, 8) == []
    assert [p.as_json() for p in parse(raw, BOUNDS, 8)] == raw


@pytest.mark.parametrize(
    "raw",
    [
        number("server.cpu.peak", "lte", 90),
        number("server.cpu.peak", "lte", -0.1),
        number("server.cpu.peak", "eq", 0.9),
        number("server.minutes_since_change", "eq", 5),
        number("server.alerts.count", "lte", 1.5),
        number("server.alerts.count", "lte", -1),
        number("server.alerts.count", "lte", 10**400),
        number("server.alerts.count", "lte", float("inf")),
        number("server.alerts.count", "lte", float("nan")),
        number("server.alerts.count", "lte", True),
        number("server.alerts.count", "lte", "3"),
        number("server.alerts.count", "lte", None),
        number("server.status", "eq", 1),
        {"belief": "server.console", "op": "eq", "value": "none"},
    ],
)
def test_a_limit_out_of_range_or_of_the_wrong_kind_is_refused(raw: dict) -> None:
    assert lint([raw], BOUNDS, 8)


@pytest.mark.parametrize(
    "raw",
    [
        number("server.error_logs.total", "lte", 3),
        {"belief": "server.cpu.peak", "op": "lte", "value": {"threshold": "error_lines"}},
        {"belief": "context.quota.concern", "op": "eq", "value": "none"},
        {"belief": "server.error_logs.total", "op": "eq", "value": {"threshold": "error_lines"}},
    ],
)
def test_a_drafted_context_holds_no_typed_limit_and_no_by_hand_belief(raw: dict) -> None:
    assert lint([raw], BOUNDS, 8) == []
    assert lint([raw], BOUNDS, 8, drafted=True)


@pytest.mark.parametrize(
    ("raw", "actual", "expected"),
    [
        (number("server.cpu.peak", "lte", 0.9), 0.9, True),
        (number("server.cpu.peak", "lte", 0.9), 0.91, False),
        (number("server.cpu.peak", "gte", 0.9), 0.89, False),
        (number("server.alerts.count", "eq", 2), 2.0, True),
        (number("server.alerts.count", "eq", 2), 3.0, False),
        (number("server.alerts.count", "eq", 0), None, False),
        (number("server.cpu.peak", "lte", 1), None, False),
    ],
)
def test_a_typed_limit_compares_and_an_unread_number_never_passes(
    raw: dict, actual: float | None, expected: bool
) -> None:
    found = server(over={raw["belief"]: actual})
    assert parse([raw], BOUNDS, 8)[0].holds(found, BOUNDS) is expected


def test_an_unknown_belief_satisfies_no_predicate() -> None:
    ne = plan([{"belief": "context.health.concern", "op": "ne", "value": "danger"}])
    assert ne.applies_to(server(over={"context.health.concern": "unknown"}), BOUNDS) is False
    bool_test = plan([{"belief": "server.fault.present", "op": "is_false"}])
    assert bool_test.applies_to(server(over={"server.fault.present": None}), BOUNDS) is False


# ── selection ──


@pytest.mark.parametrize(
    ("guards", "skip"),
    [
        (Guards(True, False, False, False, True, True, True), Skip.TICKET_NOT_OPEN),
        (Guards(True, True, True, False, True, True, True), Skip.SECURITY_HOLD),
        (Guards(True, True, False, True, True, True, True), Skip.MASS_INCIDENT),
        (Guards(True, True, False, False, False, True, True), Skip.NOT_FIRST_HANDOFF),
        (Guards(True, True, False, False, True, False, True), Skip.CUES_NOT_DONE),
        (Guards(True, True, False, False, True, True, False), Skip.CUES_STALE),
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
    off = Guards(False, True, False, False, True, True, True)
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
    guards = Guards(True, True, False, False, True, True, True, frozenset({"srv-1"}))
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
            ("server.power", "empty", {}),
        ],
        [("context.health", "ok", {})],
        1,
    )
    assert plan().applies_to(b, BOUNDS)


READ_AT = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def beliefs(own: list, ticket_wide: list | None = None) -> ResourceBeliefs:
    return resource_beliefs(
        "srv-1", "p", "server", "named", own, ticket_wide or [], 1, read_at=READ_AT
    )


NUMBERS = [n for n, spec in BELIEFS.items() if spec.by_hand and spec.unit is not None]
VERDICTS = [n for n, spec in BELIEFS.items() if spec.by_hand and spec.unit is None]


@pytest.mark.parametrize("status", [None, "unavailable", "refused", "cut"])
def test_a_cue_that_was_not_read_in_full_gives_no_number_and_no_verdict(status: str | None) -> None:
    templates = ["cpu", "memory", "alerts", "state"]
    evidence = {"peak": 0.1, "latest": 0.1, "alerts": [], "updated": READ_AT.isoformat()}
    own = [(f"server.{t}", status, evidence) for t in templates] if status else []
    context = ["account", "quota", "access", "security", "request", "history"]
    wide: list = [(f"context.{t}", status, {"tickets": []}) for t in context] if status else []

    b = beliefs(own + wide, wide)

    assert [b.get(n) for n in NUMBERS] == [None] * 7
    never_asked = {n for n in VERDICTS if BELIEFS[n].on_demand and status is None}
    assert {n: b.get(n) for n in VERDICTS} == {
        n: None if n in never_asked else "unknown" for n in VERDICTS
    }


def test_the_numbers_come_from_what_the_cues_stored() -> None:
    b = beliefs(
        [
            ("server.cpu", "ok", {"peak": 0.93, "latest": 0.4}),
            ("server.memory", "ok", {"peak": 0.5, "latest": 0.2}),
            ("server.alerts", "ok", {"alerts": [{"severity": "critical"}, {"severity": "low"}]}),
            ("server.state", "ok", {"status": "SHUTOFF", "updated": "2026-12-01T11:47:30Z"}),
            ("context.history", "ok", {"tickets": ["T-1", "T-2", "T-3"]}),
        ]
    )
    assert {n: b.get(n) for n in NUMBERS} == {
        "server.cpu.peak": 0.93,
        "server.cpu.latest": 0.4,
        "server.memory.peak": 0.5,
        "server.memory.latest": 0.2,
        "server.minutes_since_change": 12.0,
        "server.alerts.count": 2.0,
        "context.history.tickets": 3.0,
    }
    assert b.get("server.alerts.concern") == "danger"


def test_an_empty_count_is_zero_and_an_empty_measure_is_unread() -> None:
    b = beliefs(
        [
            ("server.cpu", "empty", {}),
            ("server.alerts", "empty", {}),
            ("context.history", "empty", {"tickets": []}),
        ]
    )
    assert b.get("server.alerts.count") == b.get("context.history.tickets") == 0.0
    assert b.get("server.cpu.peak") is None


@pytest.mark.parametrize("updated", [None, "", "yesterday", "2026-12-01T12:00:01+00:00"])
def test_a_change_with_no_usable_time_or_after_the_run_gives_no_minutes(updated: object) -> None:
    b = beliefs([("server.state", "ok", {"status": "SHUTOFF", "updated": updated})])
    assert b.get("server.minutes_since_change") is None


# ── coverage ──


def test_an_approval_older_than_a_belief_is_not_held_back_by_it() -> None:
    covered = {"server.status": ["SHUTOFF"]}
    assert is_covered(server(), covered, BOUNDS)
    assert not is_covered(server(over={"server.status": "ERROR"}), covered, BOUNDS)
    assert not is_covered(server(), {}, BOUNDS)


def test_an_on_demand_verdict_nobody_read_is_familiar_but_a_problem_is_not() -> None:
    covered = coverage_of([server()] * 5, BOUNDS, 5)
    assert is_covered(server(over={"context.quota.concern": "none"}), covered, BOUNDS)
    assert not is_covered(server(over={"context.quota.concern": "warn"}), covered, BOUNDS)


@pytest.mark.parametrize("status", ["unavailable", "refused", "cut"])
@pytest.mark.parametrize(
    "template", ["context.quota", "context.access", "context.security", "context.request"]
)
def test_an_on_demand_check_that_could_not_be_read_is_not_taken_for_no_problem(
    template: str, status: str
) -> None:
    row: tuple[str, str, dict[str, object]] = (template, status, {})
    own, wide = ([row], []) if template == "context.quota" else ([], [row])
    failed = resource_beliefs("srv-1", "p", "server", "named", own, wide, 1)
    never_asked = resource_beliefs("srv-1", "p", "server", "named", [], [], 1)
    covered = {f"{template}.concern": ["none"]}
    assert is_covered(never_asked, covered, BOUNDS)
    assert not is_covered(failed, covered, BOUNDS)


def test_a_belief_that_is_not_a_name_is_refused_not_a_crash() -> None:
    assert lint([{"belief": ["server.status"], "op": "eq", "value": "SHUTOFF"}], BOUNDS, 8)


def test_exactly_with_a_preset_is_a_person_s_condition() -> None:
    raw = {"belief": "server.error_logs.total", "op": "eq", "value": {"threshold": "error_lines"}}
    assert not lint([raw], BOUNDS, 8) and is_by_hand(raw)
    assert lint([raw], BOUNDS, 8, drafted=True)


def test_two_ways_to_say_none_are_one_condition() -> None:
    def said(op: str, number: float, belief: str = "server.alerts.count") -> str:
        return meaning_of({"belief": belief, "op": op, "value": {"number": number}}, BOUNDS)

    assert said("lte", 0) == said("eq", 0) != said("gte", 0)
    assert said("lte", 1) != said("eq", 1)
    assert said("lte", 0, "server.cpu.peak") != said("gte", 0, "server.cpu.peak")


def test_a_measured_number_is_familiar_whatever_it_reads_but_not_when_unread() -> None:
    covered = coverage_of([server(over={"server.cpu.peak": 0.1})] * 5, BOUNDS, 5)
    assert is_covered(server(over={"server.cpu.peak": 0.99}), covered, BOUNDS)
    assert not is_covered(server(), covered, BOUNDS)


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
