"""Tests for wiring the live runbook catalog into InferNode (F12)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from ai_engine.graph.nodes.infer.node import infer
from ai_engine.graph.nodes.infer.proposals import RouteProposal, RunbookProposal
from ai_engine.graph.state import TriageState
from ai_engine.graph.ticket import CategoryOption, PIILevel, RunbookOption, TicketMasked


def _state(runbooks: list[RunbookOption]) -> TriageState:
    return TriageState(
        ticket=TicketMasked(
            ticket_public_id="TKT-TEST-1",
            subject_masked="Please unlock my account",
            body_masked="My account is locked after 5 failed attempts.",
            pii_level=PIILevel.ROUTINE,
        ),
        request_id="req-1",
        retrieval_floor=0.5,
        categories=[CategoryOption(slug="access", description="IAM and account access")],
        runbooks=runbooks,
    )


def _fake_chat(monkeypatch, reply: dict):
    captured: dict[str, str] = {}

    def complete(system_prompt: str, user_prompt: str, **kwargs):
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return SimpleNamespace(
            text=json.dumps(reply),
            tokens_in=10,
            tokens_out=10,
            cost_usd=0.0,
            model="test-model",
        )

    monkeypatch.setattr("ai_engine.graph.nodes.infer.node.clients.chat.complete", complete)
    return captured


def test_infer_keeps_valid_catalog_runbook(monkeypatch):
    rb = RunbookOption(
        code="RB-UNLOCK-ACCOUNT",
        title="Unlock user account",
        required_fields=["target_username"],
        target_rule="reporter",
        risk="low",
    )
    captured = _fake_chat(
        monkeypatch,
        {
            "proposed_intent": "runbook",
            "runbook_id": "RB-UNLOCK-ACCOUNT",
            "draft_payload": {"target_username": "lan.nt"},
            "self_confidence": 91.0,
        },
    )

    out = infer(_state([rb]))

    assert "RB-UNLOCK-ACCOUNT" in captured["user"]
    assert isinstance(out["proposal"].root, RunbookProposal)
    assert out["proposal"].root.runbook_id == "RB-UNLOCK-ACCOUNT"


def test_infer_downgrades_hallucinated_runbook_to_route_to_team(monkeypatch):
    rb = RunbookOption(
        code="RB-UNLOCK-ACCOUNT",
        title="Unlock user account",
        required_fields=["target_username"],
        target_rule="reporter",
        risk="low",
    )
    _fake_chat(
        monkeypatch,
        {
            "proposed_intent": "runbook",
            "runbook_id": "onboard-new-developer",
            "draft_payload": {"role": "backend"},
            "self_confidence": 82.0,
        },
    )

    out = infer(_state([rb]))

    assert isinstance(out["proposal"].root, RouteProposal)
    assert "onboard-new-developer" in out["proposal"].root.rationale


def test_infer_downgrades_runbook_when_catalog_is_empty(monkeypatch):
    captured = _fake_chat(
        monkeypatch,
        {
            "proposed_intent": "runbook",
            "runbook_id": "ec2-reboot-instance",
            "draft_payload": {"instance_id": "app-02"},
            "self_confidence": 55.0,
        },
    )

    out = infer(_state([]))

    assert "none available" in captured["user"]
    assert isinstance(out["proposal"].root, RouteProposal)
