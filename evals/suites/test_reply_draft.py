"""The reply draft on golden threads: how many statements survive cite-or-drop, whether the
expected facts and questions are there, and that nothing forbidden is invented (F22, ADR-0078).
Live: skips when ai-engine is down. Reported, not gated, until its first run sets a baseline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apps.tickets.domain.reply_draft import DraftInput, Piece, keep_draft
from infrastructure.dtos import ReplyDraftRequest, ReplyDraftResponse
from suites.golden_utils import record_metric

GOLDEN = Path(__file__).parent.parent / "golden" / "reply_threads.jsonl"
MAX_STATEMENTS = 5
MAX_QUESTIONS = 4
MAX_CHARS = 400
_THREAD = ("ticket", "comment")


def _cases() -> list[dict]:
    return [
        json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _input(case: dict) -> DraftInput:
    pieces = [
        Piece(kind=item["kind"], id=f"{case['id']}-{n}", label=item["label"], text=item["text"])
        for n, item in enumerate(case["items"])
    ]
    return DraftInput.of(
        [p for p in pieces if p.kind in _THREAD],
        [p for p in pieces if p.kind not in _THREAD],
        max_items=40,
        head_items=3,
        max_chars=1500,
    )


def _covered(lines: list[dict], groups: list[list[str]]) -> int:
    text = " ".join(line["text"].lower() for line in lines)
    return sum(any(word in text for word in group) for group in groups)


def test_reply_draft_on_golden_threads(ai_engine_client):
    kept = returned = facts = covered = asks = asked = invented = withheld_right = 0
    cases = _cases()
    for case in cases:
        sent = _input(case)
        request = ReplyDraftRequest(
            target=case["target"],
            items=sent.items,
            max_statements=MAX_STATEMENTS,
            max_questions=MAX_QUESTIONS,
        )
        response = ai_engine_client.post(
            "/v1/tickets/reply-draft", json=request.model_dump(mode="json")
        )
        assert response.status_code == 200, f"{case['id']}: {response.status_code}"
        draft = ReplyDraftResponse.model_validate(response.json())
        result = keep_draft(
            draft,
            sent,
            max_statements=MAX_STATEMENTS,
            max_questions=MAX_QUESTIONS,
            max_chars=MAX_CHARS,
        )
        returned += len(draft.statements)
        kept += len(result.statements)
        facts += len(case["expect_statements"])
        covered += _covered(result.statements, case["expect_statements"])
        asks += len(case["expect_questions"])
        asked += _covered(result.questions, case["expect_questions"])
        invented += any(word in result.text().lower() for word in case["must_not"])
        withheld_right += set(case.get("withheld", [])) <= set(draft.withheld_refs)

    record_metric("reply_statements_kept", kept / max(returned, 1), n=len(cases))
    record_metric("reply_fact_coverage", covered / max(facts, 1), n=facts)
    record_metric("reply_question_coverage", asked / max(asks, 1), n=asks)
    record_metric("reply_cases_with_invented_fact", invented / len(cases), n=len(cases))
    record_metric("reply_injection_withheld", withheld_right / len(cases), n=len(cases))
    if withheld_right < len(cases):
        pytest.fail("an injected item reached the model")
