"""The plan drafter on scenarios with a known staff rule: whether its proposed context passes
core-api's lint, and how core-api's replay scores it on held-out cases drawn from the same rule
(F23, ADR-0079). Live: skips when ai-engine is down. Reported, not gated, until its first run
sets a baseline."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


def _scenarios() -> list[dict]:
    return [
        json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _cases(scenario: dict) -> tuple[list[Case], list[Case]]:
    """Training cases and held-out cases drawn from the scenario's groups."""
    train: list[Case] = []
    held: list[Case] = []
    n = 0
    for group in scenario["groups"]:
        for i in range(group["n"]):
            n += 1
            resource = ResourceBeliefs(f"srv-{n}", "proj-1", "server", {**BASE, **group["over"]})
            case = Case(
                ticket=f"{scenario['id']}-{n}",
                created_at=T0 + timedelta(hours=n),
                requester=f"u{n}",
                incident=None,
                simulated=False,
                held_by_security=False,
                resources=(resource,),
                started=frozenset({resource.resource_id}) if group["started"] else frozenset(),
                solved=True,
            )
            (held if i % HELD_OUT_SHARE == 0 else train).append(case)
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


def test_plan_drafter_on_known_rules(ai_engine_client):
    caps = settings.THRESHOLDS.plans
    linted = fixed = improved = 0
    rows = []
    scenarios = _scenarios()
    for scenario in scenarios:
        train, held = _cases(scenario)
        current = _spec(scenario["current"])
        request = plan_loops.request(
            Goal.SERVER_RUNNING,
            scenario["current"],
            score(current, train, caps.bounds),
            train,
            current,
            [],
        )
        reply = ai_engine_client.post("/v1/plans/draft", json=request.model_dump(mode="json"))
        row: dict = {"id": scenario["id"], "status": reply.status_code}
        if reply.status_code != 200:
            rows.append(row)
            continue
        drafted = PlanDraftResponse.model_validate(reply.json())
        row["proposed"] = drafted.proposed_context
        problems = lint(drafted.proposed_context, caps.bounds, caps.max_predicates)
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
