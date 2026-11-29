"""
Trust scorer — spec §7 / ADR-0003. The one property that MUST hold no
matter how the underlying model is recalibrated: llm_self_confidence is
never part of the feature set.
"""

from apps.tickets.domain.patterns import PIILevel
from infrastructure.dtos import (
    ClassificationSignals,
    PolicySignals,
    RetrievalSignals,
    TrustSignals,
)

import pytest
from pydantic import ValidationError

from config.settings.base import RetrievalThresholds
from apps.tickets.domain.trust_scorer import (
    FEATURES,
    extract_features,
    score,
)


def make_signals(**overrides) -> TrustSignals:
    s = TrustSignals(
        retrieval=RetrievalSignals(rerank_top1=0.9, rerank_margin=0.3, docs_above_floor=3),
        policy=PolicySignals(
            pii_level=PIILevel.ROUTINE,
            injection_detected=False,
            mass_incident=False,
        ),
        classification=ClassificationSignals(category_choice="network", category_confidence=0.9),
        llm_self_confidence=99.0,
    )
    for path, value in overrides.items():
        group, field = path.split(".")
        setattr(getattr(s, group), field, value)
    return s


def test_llm_self_confidence_excluded_from_features():
    assert "llm_self_confidence" not in FEATURES


def test_llm_self_confidence_does_not_change_score():
    s1 = make_signals()
    s1.llm_self_confidence = 99.0
    s2 = make_signals()
    s2.llm_self_confidence = 1.0
    assert score(s1).value == score(s2).value


def test_pool_size_does_not_change_score():
    small = make_signals(**{"retrieval.pool_size": 10})
    large = make_signals(**{"retrieval.pool_size": 300})
    assert score(small).value == score(large).value
    assert not any("pool" in f for f in FEATURES)


def test_score_is_deterministic():
    s = make_signals()
    assert score(s).value == score(s).value


def test_higher_retrieval_quality_yields_higher_score():
    weak = make_signals(**{"retrieval.rerank_top1": 0.2, "retrieval.rerank_margin": 0.0})
    strong = make_signals(**{"retrieval.rerank_top1": 0.95, "retrieval.rerank_margin": 0.4})
    assert score(strong).value > score(weak).value


def test_score_bounded_in_unit_interval():
    result = score(make_signals())
    assert 0.0 <= result.value <= 1.0


def test_contributions_present_for_every_feature():
    result = score(make_signals())
    assert set(result.contributions.keys()) == set(FEATURES)


def test_extract_features_covers_all_declared_features():
    x = extract_features(make_signals())
    assert set(x.keys()) == set(FEATURES)


def test_the_auto_reply_quote_checks_are_no_longer_features():
    removed = {"quote_match_ratio", "quote_source_in_topk", "negation_consistent"}
    assert not removed & set(FEATURES)
    assert not removed & set(score(make_signals()).contributions)


def test_signals_stored_before_the_quote_checks_went_still_score():
    """Checks that an `ai_runs.trust_signals` row with the old generation and KB fields still
    loads and scores the same as one without them."""
    stored = make_signals().model_dump(mode="json")
    stored["generation"] = {
        "quote_match_ratio": 0.0,
        "quote_source_in_topk": False,
        "negation_consistent": True,
    }
    stored["policy"] |= {"kb_auto_reply_allowed": False, "kb_risk_tier": "high"}

    assert score(TrustSignals(**stored)) == score(make_signals())


def test_bm25_keyword_hit_is_no_longer_a_feature():
    assert "bm25_keyword_hit" not in FEATURES
    assert "bm25_keyword_hit" not in extract_features(make_signals())


def test_thresholds_without_a_floor_fail_to_load():
    """No Python default: a floor nobody chose would gate every ticket's
    refuse-before-LLM decision (hard rule 2)."""

    with pytest.raises(ValidationError, match="floor"):
        RetrievalThresholds(  # type: ignore[call-arg]  # the missing key is the test
            margin=0.08,
        )
