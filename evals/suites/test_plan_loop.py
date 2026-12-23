"""The whole offline loop on synthetic support desks with random hidden rules (F23, ADR-0079):
what it drafts, whether approval would pass it, and how an approved plan then does on tickets
neither saw. The random drafter needs no model; the live tests skip when ai-engine is down.
Reported, not gated, except that no approved plan may break a fixed guard."""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from infrastructure.ai_engine import AIEngineUnavailable
from infrastructure.dtos import PlanDraftRequest, PlanDraftResponse
from suites.golden_utils import record_metric
from suites.plan_worlds import (
    CONDITIONS,
    Outcome,
    World,
    drafting_with,
    rare_danger,
    run_world,
    worlds,
)

COUNT = 240
PARALLEL = 8


def _run(found: list[World], draft) -> list[Outcome]:
    with drafting_with(draft), ThreadPoolExecutor(PARALLEL) as pool:
        return list(pool.map(run_world, found))


def _live(client: httpx.Client):
    def draft(request: PlanDraftRequest) -> PlanDraftResponse:
        reply = client.post("/v1/plans/draft", json=request.model_dump(mode="json"))
        if reply.status_code != 200:
            raise AIEngineUnavailable(str(reply.status_code))
        return PlanDraftResponse.model_validate(reply.json())

    return draft


def _record(prefix: str, outcomes: list[Outcome]) -> None:
    approved = [o for o in outcomes if o.approved]
    possible = [o for o in outcomes if not o.rule_problems]
    fires = sum(o.fires for o in approved)
    wrong = sum(o.wrong for o in approved)
    rows = [
        {"id": o.world.id, "approved": o.approved, "wrong": o.wrong, "fires": o.fires}
        for o in outcomes
    ]
    record_metric(f"{prefix}_wrong_start_rate", wrong / fires if fires else 0.0, n=fires, rows=rows)
    if possible:
        found = sum(o.approved for o in possible)
        record_metric(f"{prefix}_approved_of_possible", found / len(possible), n=len(possible))
    wanted = sum(o.wanted for o in approved)
    if wanted:
        record_metric(f"{prefix}_starts_covered", (fires - wrong) / wanted, n=wanted)
    print(
        prefix, "approved", len(approved), "of possible", len(possible), "wrong", wrong, "/", fires
    )


def test_worlds_are_the_same_for_the_same_seeds():
    assert worlds(5, first=3) == worlds(8)[3:]


def test_a_random_drafter_gets_no_guard_breaking_plan_approved():
    rng = random.Random("sabotage")

    def draft(request: PlanDraftRequest) -> PlanDraftResponse:
        return PlanDraftResponse(proposed_context=rng.sample(CONDITIONS, rng.randint(0, 3)))

    with drafting_with(draft):
        outcomes = [run_world(w) for w in worlds(60)]

    assert any(not o.approved for o in outcomes)
    assert sum(o.guard_breaks for o in outcomes) == 0


def test_a_plan_never_starts_a_server_under_a_verdict_its_history_never_had():
    logs = {
        "belief": "server.error_logs.total",
        "op": "lte",
        "value": {"threshold": "no_error_lines"},
    }

    with drafting_with(lambda request: PlanDraftResponse(proposed_context=[logs])):
        outcomes = [run_world(w) for w in rare_danger(5, 0.12, unseen=True)]

    assert any(o.approved for o in outcomes)
    assert all(o.wrong == 0 and o.fires > 0 for o in outcomes if o.approved)


@pytest.mark.parametrize(
    ("prefix", "found"),
    [
        ("plan_loop", worlds(COUNT, first=1000)),
        ("plan_loop_unseen_danger", rare_danger(40, 0.12, unseen=True)),
        ("plan_loop_rare_danger", rare_danger(60, 0.005)),
    ],
    ids=["desks", "unseen danger", "rare danger"],
)
def test_the_loop_on_synthetic_desks(ai_engine_client, prefix, found):
    outcomes = _run(found, _live(ai_engine_client))

    _record(prefix, outcomes)
    assert sum(o.guard_breaks for o in outcomes) == 0
