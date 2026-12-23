"""POST /v1/plans/draft: a proposed runbook plan context from training cases (F23)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError, LLMResult
from ai_engine.main import app


class _Model:
    model = "m"

    def __init__(self, answer: str | Exception) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def complete(self, system_prompt, user_prompt, *, schema_name, schema, temperature=None):
        self.prompts.append(user_prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResult(text=self.answer, tokens_in=3, tokens_out=2, model="m", cost_usd=0.01)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def model(monkeypatch):
    def use(answer: str | Exception) -> _Model:
        fake = _Model(answer)
        monkeypatch.setattr(clients, "plan_draft", fake)
        return fake

    return use


def _body(**overrides):
    return {
        "goal": "server_running",
        "goal_meaning": "start a stopped server",
        "beliefs": [
            {"name": "server.fault.present", "kind": "bool", "ops": ["is_false", "is_true"]}
        ],
        "bounds": ["no_error_lines"],
        "max_predicates": 8,
        "current_context": [],
        "failures": [{"kind": "false_fire", "resources": [{"server.fault.present": True}]}],
        **overrides,
    }


def test_a_model_failure_is_a_502(client, model):
    model(AllLLMDownError("down"))
    assert client.post("/v1/plans/draft", json=_body()).status_code == 502


def test_an_unreadable_answer_is_a_502(client, model):
    model("not json")
    assert client.post("/v1/plans/draft", json=_body()).status_code == 502


def test_the_drafted_context_is_returned_as_a_proposal(client, model):
    context = [{"belief": "server.fault.present", "op": "is_false"}]
    model(json.dumps({"context": context, "rationale": "faults fired wrongly"}))
    out = client.post("/v1/plans/draft", json=_body()).json()
    assert out["proposed_context"] == context
    assert out["proposed_rationale"] == "faults fired wrongly"


def test_the_prompt_carries_the_correct_starts(client, model):
    fake = model(json.dumps({"context": []}))
    right = [{"cases": 14, "beliefs": {"resource.source": "named"}}]
    client.post("/v1/plans/draft", json=_body(successes=right))
    shown = fake.prompts[0].split("## Correct starts")[1].split("## Training cases it got wrong")[0]
    assert '"cases": 14' in shown and '"resource.source": "named"' in shown


def test_the_prompt_carries_the_failures_and_the_lint_problems(client, model):
    fake = model(json.dumps({"context": []}))
    client.post("/v1/plans/draft", json=_body(lint_problems=["predicate 0: not a belief"]))
    assert "false_fire" in fake.prompts[0] and "predicate 0: not a belief" in fake.prompts[0]
