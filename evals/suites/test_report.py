"""
report.py's reading of a run's results. Offline: no model, no database.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from report import evaluate  # noqa: E402


def _results(
    cases_by_category: dict[str, int], by_category: dict[str, float] | None = None
) -> dict:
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
            "by_category": {"access": 0.9} if by_category is None else by_category,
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


def test_an_unmeasured_category_jev_chose_wrongly_still_fails_the_floor():
    results = _results({"access": 10}, {"access": 0.9, "billing": 0.0})
    results["per_category_f1"]["wrong_picks_by_category"] = {"billing": 2}

    failures, notes = evaluate(results, {})

    assert failures == ["category_f1[billing] 0.000 < 0.85"]
    assert (
        "category_f1[billing]: unmeasured (routable, no golden cases);"
        " chosen for 2 ticket(s) of another category"
    ) in notes


def test_a_result_without_case_counts_lists_nothing_as_unmeasured():
    results = _results({})
    del results["per_category_f1"]["cases_by_category"]

    _, notes = evaluate(results, {})

    assert not any("unmeasured" in n for n in notes)


def test_nothing_is_listed_unmeasured_when_the_classification_suite_did_not_run():
    results = _results({})
    del results["per_category_f1"]

    _, notes = evaluate(results, {})

    assert not any("unmeasured" in n for n in notes)
