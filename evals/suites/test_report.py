"""
report.py's reading of a run's results. Offline: no model, no database.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from report import evaluate  # noqa: E402


def _results(cases_by_category: dict[str, int]) -> dict:
    return {
        "category_set": {
            "value": 3.0,
            "categories": [
                {"slug": "access", "version": 1, "is_security": False, "is_routable": True},
                {"slug": "billing", "version": 1, "is_security": False, "is_routable": True},
                {"slug": "legacy", "version": 1, "is_security": False, "is_routable": False},
            ],
        },
        "per_category_f1": {
            "value": 0.9,
            "by_category": {"access": 0.9},
            "cases_by_category": cases_by_category,
        },
    }


def test_a_routable_category_with_no_golden_cases_is_listed_as_unmeasured():
    failures, notes = evaluate(_results({"access": 10}), {})

    assert "category_f1[billing]: unmeasured (routable, no golden cases)" in notes
    assert not any("legacy" in n for n in notes)
    assert not any("access]: unmeasured" in n for n in notes)
    assert failures == []


def test_an_unmeasured_category_is_not_a_failure():
    failures, _ = evaluate(_results({}), {})

    assert failures == []


def test_nothing_is_listed_unmeasured_when_the_classification_suite_did_not_run():
    results = _results({})
    del results["per_category_f1"]

    _, notes = evaluate(results, {})

    assert not any("unmeasured" in n for n in notes)
