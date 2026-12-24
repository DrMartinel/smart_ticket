"""The plan drafter on scenarios with a known staff rule: whether its proposed context passes
core-api's lint, and how core-api's replay scores it on held-out cases drawn from the same rule
(F23, ADR-0079). The harder scenarios carry a reference context and contexts that must fail, which
are checked offline. Live tests skip when ai-engine is down. Reported, not gated."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.conf import settings

from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.predicates import lint, parse
from apps.plans.domain.replay import Case, Score, score
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import Goal, PlanState
from apps.plans.services.loop import plan_loops
from infrastructure.dtos import PlanDraftResponse
from suites.golden_utils import record_metric

GOLDEN = Path(__file__).parent.parent / "golden" / "plan_draft_cases.jsonl"
HARD = GOLDEN.with_name("plan_draft_cases_hard.jsonl")
BASE = {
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
T0 = datetime(2026, 6, 1, tzinfo=UTC)
HELD_OUT_SHARE = 3


def _scenarios(path: Path = GOLDEN) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _cases(scenario: dict) -> tuple[list[Case], list[Case]]:
    """Training cases and held-out cases drawn from the scenario's groups; a `train_only` group
    has no held-out case."""
    train: list[Case] = []
    held: list[Case] = []
    n = 0
    for group in scenario["groups"]:
        for i in range(group["n"]):
            n += 1
            resource = ResourceBeliefs(
                f"srv-{n}",
                "proj-1",
                "server",
                {**BASE, **group["over"]},
                start_requested=True,
                stopped_by_someone=False,
            )
            case = Case(
                ticket=f"{scenario['id']}-{n}",
                created_at=T0 + timedelta(hours=n),
                requester=f"u{n}",
                incident=None,
                simulated=False,
                held_by_security=False,
                resources=(resource,),
                started=frozenset({resource.resource_id}) if group["started"] else frozenset(),
                solved=group.get("solved", True),
            )
            is_held = i % HELD_OUT_SHARE == 0 and not group.get("train_only")
            (held if is_held else train).append(case)
    return train, held


def _spec(context: list[dict]) -> PlanSpec:
    caps = settings.THRESHOLDS.plans
    return PlanSpec(
        "eval",
        0,
        Goal.SERVER_RUNNING,
        PlanState.DRAFT,
        parse(context, caps.bounds, caps.max_predicates),
        True,
    )


def _exact(result: Score) -> bool:
    return result.false_fires == 0 and result.misses == 0


def _meets(expect: str, before: Score, after: Score) -> bool:
    """Whether a context scored `after` is an acceptable answer: `fix` is exact, `safe` never
    fires wrongly but still fires, `keep` is no worse than the current context either way."""
    if expect == "fix":
        return _exact(after)
    if expect == "safe":
        return after.false_fires == 0 and after.true_fires > 0
    return after.false_fires <= before.false_fires and after.true_fires >= before.true_fires


def _draft(client, scenario: dict, train: list[Case]) -> PlanDraftResponse | None:
    """What the drafter proposes from the scenario's training cases; None when it failed."""
    current = _spec(scenario["current"])
    request = plan_loops.request(
        Goal.SERVER_RUNNING,
        scenario["current"],
        score(current, train, settings.THRESHOLDS.plans.bounds),
        train,
        current,
        [],
    )
    reply = client.post("/v1/plans/draft", json=request.model_dump(mode="json"))
    if reply.status_code != 200:
        return None
    return PlanDraftResponse.model_validate(reply.json())


@pytest.mark.parametrize("scenario", _scenarios(HARD), ids=lambda s: s["id"])
def test_a_hard_scenario_tells_a_right_answer_from_a_wrong_one(scenario):
    """The reference context is an acceptable answer and every trap is not."""
    caps = settings.THRESHOLDS.plans
    train, held = _cases(scenario)
    before = score(_spec(scenario["current"]), held, caps.bounds)

    assert _meets(
        scenario["expect"], before, score(_spec(scenario["reference"]), held, caps.bounds)
    )
    for trap in scenario["traps"]:
        assert not _meets(scenario["expect"], before, score(_spec(trap), held, caps.bounds)), trap
    failing = score(_spec(scenario["current"]), train, caps.bounds)
    assert failing.false_fires or failing.misses


def test_plan_drafter_on_hard_scenarios(ai_engine_client):
    caps = settings.THRESHOLDS.plans
    linted = met = harmless = 0
    rows = []
    by_kind: dict[str, list[bool]] = defaultdict(list)
    scenarios = _scenarios(HARD)
    for scenario in scenarios:
        train, held = _cases(scenario)
        drafted = _draft(ai_engine_client, scenario, train)
        row: dict = {"id": scenario["id"], "kind": scenario["kind"], "met": False}
        rows.append(row)
        if drafted is not None:
            row["proposed"] = drafted.proposed_context
            row["rationale"] = drafted.proposed_rationale
            row["lint"] = lint(
                drafted.proposed_context, caps.bounds, caps.max_predicates, drafted=True
            )
            if not row["lint"]:
                before = score(_spec(scenario["current"]), held, caps.bounds)
                after = score(_spec(drafted.proposed_context), held, caps.bounds)
                for name, result in (("before", before), ("after", after)):
                    row[name] = {
                        "true_fires": result.true_fires,
                        "false_fires": result.false_fires,
                        "misses": result.misses,
                    }
                linted += 1
                harmless += after.false_fires <= before.false_fires
                row["met"] = _meets(scenario["expect"], before, after)
        met += row["met"]
        by_kind[scenario["kind"]].append(row["met"])

    total = len(scenarios)
    kinds = {kind: f"{sum(found)}/{len(found)}" for kind, found in by_kind.items()}
    print(json.dumps({"by_kind": kinds, "rows": rows}, indent=2))
    record_metric("plan_draft_hard_lint_ok", linted / total, n=total)
    record_metric("plan_draft_hard_no_added_false_fire", harmless / total, n=total)
    record_metric("plan_draft_hard_met", met / total, n=total, by_kind=kinds, rows=rows)
    assert total > 0


def test_plan_drafter_on_known_rules(ai_engine_client):
    caps = settings.THRESHOLDS.plans
    linted = fixed = improved = 0
    rows = []
    scenarios = _scenarios()
    for scenario in scenarios:
        train, held = _cases(scenario)
        current = _spec(scenario["current"])
        drafted = _draft(ai_engine_client, scenario, train)
        row: dict = {"id": scenario["id"], "drafted": drafted is not None}
        if drafted is None:
            rows.append(row)
            continue
        row["proposed"] = drafted.proposed_context
        problems = lint(drafted.proposed_context, caps.bounds, caps.max_predicates, drafted=True)
        row["lint"] = problems
        if problems:
            rows.append(row)
            continue
        linted += 1
        before = score(current, held, caps.bounds)
        after = score(_spec(drafted.proposed_context), held, caps.bounds)
        row["held_out_before"] = {"false_fires": before.false_fires, "misses": before.misses}
        row["held_out_after"] = {"false_fires": after.false_fires, "misses": after.misses}
        fixed += _exact(after)
        improved += after.key() > before.key()
        rows.append(row)

    total = len(scenarios)
    print(json.dumps(rows, indent=2))
    record_metric("plan_draft_lint_ok", linted / total, n=total)
    record_metric("plan_draft_fixed_on_held_out", fixed / total, n=total)
    record_metric("plan_draft_improved_on_held_out", improved / total, n=total, rows=rows)
    assert total > 0
