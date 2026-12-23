"""What a run's Jev requests cost, and that the run reports it."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest

from ai_engine.core.config import settings
from ai_engine.core.providers import clients, spend

_YES_NO = {"type": "noul", "instructions": "?"}


def _reply(usage=None):
    body = {"model": settings.jev_model, "answers": {"q": {"type": "noul", "noul": 0.4}}}
    return body if usage is None else {**body, "usage": usage}


def test_a_jev_request_is_billed_by_its_input_tokens(serve, monkeypatch):
    monkeypatch.setattr(settings, "jev_input_cost_per_1m_usd", 0.042)
    serve("jev", _reply({"input_tokens": 1_000_000, "output_tokens": 7}))

    with spend.metered() as jev:
        clients.jev.ask({}, "q", _YES_NO)
        clients.jev.ask({}, "q", _YES_NO)

    assert jev.usd == pytest.approx(0.084)


@pytest.mark.parametrize("usage", [None, {}, {"input_tokens": None}, "free"])
def test_a_reply_without_usable_usage_costs_nothing_and_still_answers(serve, caplog, usage):
    serve("jev", _reply(usage))

    with spend.metered() as jev:
        assert clients.jev.ask({}, "q", _YES_NO) == 0.4

    assert jev.usd == 0.0
    assert "usage" in caplog.text


def test_a_worker_thread_s_requests_count_in_the_caller_s_run():
    with spend.metered() as jev, ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(spend.carried(spend.record), [0.25] * 8))

    assert jev.usd == 2.0


def test_two_runs_at_once_do_not_share_a_total():
    def run(usd: float) -> float:
        with spend.metered() as jev:
            spend.record(usd)
            return jev.usd

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, [1.0, 2.0])) == [1.0, 2.0]


def test_a_triage_run_reports_the_chat_and_jev_costs_together(monkeypatch, make_state):
    from fastapi.testclient import TestClient

    from ai_engine import main
    from ai_engine.graph.nodes.emit_signals.signals import (
        ClassificationSignals,
        EngineSignals,
        RetrievalSignals,
    )

    signals = EngineSignals(
        retrieval=RetrievalSignals(rerank_top1=0.0, rerank_margin=0.0, docs_above_floor=0),
        classification=ClassificationSignals(category_choice=None, category_confidence=0.0),
        injection_detected=False,
    )
    final = make_state(signals=signals, cost_usd=0.5)

    class Graph:
        def invoke(self, state):
            spend.record(0.25)
            return final.model_dump()

    monkeypatch.setattr(main, "triage_graph", Graph())
    response = TestClient(main.app).post(
        "/v1/analyze",
        json={
            "request_id": str(UUID(int=1)),
            "ticket": final.ticket.model_dump(mode="json"),
            "retrieval_floor": 0.3,
            "min_tag_score": 0.65,
            "max_tags": 3,
            "categories": [{"slug": "network", "description": "Networks."}],
        },
    )

    assert response.status_code == 200
    assert response.json()["cost_usd"] == 0.75
