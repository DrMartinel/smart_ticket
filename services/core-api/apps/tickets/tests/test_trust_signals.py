"""
`pipeline.trust_signals`: ai-engine's findings plus the policy core-api owns. Pure, so no
database.
"""

from apps.tickets.domain.patterns import PIILevel
from apps.tickets.services.pipeline import trust_signals
from infrastructure.dtos import ClassificationSignals, EngineSignals, RetrievalSignals


def _engine(*, injection: bool = False) -> EngineSignals:
    return EngineSignals(
        retrieval=RetrievalSignals(rerank_top1=0.9, rerank_margin=0.1, docs_above_floor=2),
        classification=ClassificationSignals(category_choice="access", category_confidence=0.9),
        injection_detected=injection,
        llm_self_confidence=80.0,
    )


# --- failure paths first ------------------------------------------------------


def test_an_injection_ai_engine_found_reaches_the_policy_gate():
    """The router blocks on `policy.injection_detected`; dropped here, an
    injection would be routed like any ticket."""

    assert trust_signals(
        _engine(injection=True), PIILevel.ROUTINE, agent_handoff_reason=None
    ).policy.injection_detected


def test_the_agents_handoff_reason_reaches_the_router():
    policy = trust_signals(
        _engine(), PIILevel.ROUTINE, agent_handoff_reason="agent_step_limit"
    ).policy

    assert policy.agent_handoff_reason == "agent_step_limit"


# --- behaviour ------------------------------------------------------------------


def test_the_pii_level_is_the_tickets_and_mass_incident_is_not_set_here():
    """The PII level comes from core-api's masking; a mass incident never
    reaches ai-engine (the pipeline routes it before), so it is False."""

    policy = trust_signals(_engine(), PIILevel.SENSITIVE, agent_handoff_reason=None).policy

    assert policy.pii_level is PIILevel.SENSITIVE
    assert policy.mass_incident is False


def test_ai_engines_findings_pass_through_unchanged():
    engine = _engine()

    signals = trust_signals(engine, PIILevel.ROUTINE, agent_handoff_reason=None)

    assert signals.retrieval == engine.retrieval
    assert signals.classification == engine.classification
    assert signals.llm_self_confidence == 80.0
