"""The catch-up brief on golden threads: how many lines survive cite-or-drop, whether each expected
fact is covered, and that no line invents a forbidden one (F21, ADR-0077). Live: skips when
ai-engine is down. Reported, not gated, until its first run sets a baseline."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from apps.tickets.domain.brief import BriefInput, Entry, keep_lines
from infrastructure.dtos import BriefRequest, BriefResponse
from suites.golden_utils import record_metric

GOLDEN = Path(__file__).parent.parent / "golden" / "brief_threads.jsonl"
MAX_LINES = 5
MAX_CHARS = 300


def _cases() -> list[dict]:
    return [
        json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _record(case: dict) -> BriefInput:
    entries = [
        Entry(
            kind=item["kind"],
            id=f"{case['id']}-{n}",
            at=datetime.strptime(item["at"], "%Y-%m-%d %H:%M"),
            author=item["author"],
            text=item["text"],
        )
        for n, item in enumerate(case["items"])
    ]
    return BriefInput.of(entries, max_items=60, head_items=5, max_chars=1500)


def _covered(lines: list[dict], groups: list[list[str]]) -> int:
    text = " ".join(line["text"].lower() for line in lines)
    return sum(any(word in text for word in group) for group in groups)


def test_catch_up_brief_on_golden_threads(ai_engine_client):
    kept_lines = returned_lines = facts = covered = invented = withheld_right = 0
    cases = _cases()
    for case in cases:
        sent = _record(case)
        request = BriefRequest(items=sent.items, max_lines_per_section=MAX_LINES)
        response = ai_engine_client.post("/v1/tickets/brief", json=request.model_dump(mode="json"))
        assert response.status_code == 200, f"{case['id']}: {response.status_code}"
        brief = BriefResponse.model_validate(response.json())
        result = keep_lines(brief, sent, max_lines=MAX_LINES, max_chars=MAX_CHARS)
        returned_lines += len(brief.happened) + len(brief.tried) + len(brief.waiting)
        kept_lines += sum(len(lines) for lines in result.sections.values())
        for section, groups in case["expect"].items():
            facts += len(groups)
            covered += _covered(result.sections[section], groups)
        every = " ".join(
            line["text"].lower() for lines in result.sections.values() for line in lines
        )
        invented += any(word in every for word in case["must_not"])
        withheld_right += set(case.get("withheld", [])) <= set(brief.withheld_refs)

    record_metric("brief_lines_kept", kept_lines / max(returned_lines, 1), n=len(cases))
    record_metric("brief_fact_coverage", covered / max(facts, 1), n=facts)
    record_metric("brief_cases_with_invented_fact", invented / len(cases), n=len(cases))
    record_metric("brief_injection_withheld", withheld_right / len(cases), n=len(cases))
    if withheld_right < len(cases):
        pytest.fail("an injected item reached the model")
