"""POST /v1/agent/ticket-draft: the ticket a chat turn offers when the turn wrote none."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError, LLMResult
from ai_engine.main import app

_SECRET = "the vpn drops when I join [EMAIL_1]'s call"


class _Model:
    """Answers the one model call with `answer`, or raises it."""

    def __init__(self, answer: str | Exception) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def complete(self, system_prompt, user_prompt, *, schema_name, schema, temperature=None):
        self.prompts.append(user_prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResult(text=self.answer, tokens_in=1, tokens_out=1, model="m", cost_usd=0.0)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def model(monkeypatch):
    def use(answer: str | Exception) -> _Model:
        fake = _Model(answer)
        monkeypatch.setattr(clients, "agent", fake)
        return fake

    return use


def _body(**overrides):
    return {
        "language": "en",
        "turns": [
            {"message_masked": "I can't reach the VPN", "reply": "Which client do you use?"},
            {"message_masked": _SECRET, "reply": ""},
        ],
        **overrides,
    }


def test_a_model_failure_is_a_502_not_a_blank_draft(client, model):
    model(AllLLMDownError("down"))
    response = client.post("/v1/agent/ticket-draft", json=_body())
    assert response.status_code == 502


def test_a_draft_beyond_a_tickets_limits_is_a_502(client, model):
    model(json.dumps({"subject": "x" * 201, "body": "a long enough body"}))
    assert client.post("/v1/agent/ticket-draft", json=_body()).status_code == 502


def test_a_reply_that_is_not_json_is_a_502(client, model):
    model("Sure! Here is your ticket.")
    assert client.post("/v1/agent/ticket-draft", json=_body()).status_code == 502


def test_a_failed_draft_logs_neither_the_conversation_nor_the_reply(client, model, caplog):
    model(json.dumps({"subject": _SECRET, "body": "short"}))
    with caplog.at_level(logging.DEBUG):
        response = client.post("/v1/agent/ticket-draft", json=_body())
    assert response.status_code == 502
    assert _SECRET not in caplog.text
    assert _SECRET not in response.text


def test_a_request_without_turns_is_refused(client, model):
    fake = model(json.dumps({"subject": "VPN", "body": "it drops all the time"}))
    assert client.post("/v1/agent/ticket-draft", json=_body(turns=[])).status_code == 422
    assert fake.prompts == []


def test_the_draft_is_returned_and_the_prompt_carries_every_turn(client, model):
    fake = model(json.dumps({"subject": "VPN drops on calls", "body": "My VPN drops on calls."}))
    response = client.post("/v1/agent/ticket-draft", json=_body())
    assert response.status_code == 200
    assert response.json() == {"subject": "VPN drops on calls", "body": "My VPN drops on calls."}
    (prompt,) = fake.prompts
    assert "English" in prompt
    assert "Person: I can't reach the VPN" in prompt
    assert "Assistant: Which client do you use?" in prompt
    assert f"Person: {_SECRET}" in prompt
