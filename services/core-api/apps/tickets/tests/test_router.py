"""
Router.route() branch coverage — spec §8.1's first requirement is that
this function is testable end to end without DB/LLM/network. These tests
hold that promise: no django_db marker needed anywhere in this file.
"""

from typing import Any, get_args

from uuid import UUID

import pytest
from pydantic import ValidationError

from apps.tickets.domain.router import (
    AGENT_HANDOFF_REASONS,
    Branch,
    CategoryMeta,
    CategorySet,
    KBArticleMeta,
    ReasonCode,
    ReviewQueue,
    Router,
)
from config.settings.base import (
    AccessDeniedThresholds,
    AssignmentThresholds,
    AlertThresholds,
    BudgetThresholds,
    ClarificationThresholds,
    ClassificationThresholds,
    FewshotThresholds,
    IdentityThresholds,
    NotificationThresholds,
    IncidentThresholds,
    LifecycleThresholds,
    MaskingThresholds,
    PiiRevealThresholds,
    RetrievalThresholds,
    RoutingThresholds,
    RequesterThresholds,
    KbGapsThresholds,
    ReportsThresholds,
    AccessThresholds,
    AgentThresholds,
    CuesThresholds,
    InfraThresholds,
    SecurityThresholds,
    SlaThresholds,
    Thresholds,
)
from apps.tickets.domain.patterns import PIILevel
from infrastructure.dtos import (
    AgentHandoffReason,
    AutoReplyProposal,
    ClassificationSignals,
    GenerationSignals,
    ClarificationProposal,
    InsufficientContext,
    LLMProposalEnvelope,
    PolicySignals,
    RetrievalSignals,
    RouteProposal,
    RunbookProposal,
    TrustSignals,
)


def make_thresholds(**overrides) -> Thresholds:
    base: dict[str, Any] = dict(
        version="test",
        calibration_source="test",
        routing=RoutingThresholds(t_auto=0.88, t_route=0.72, quote_match=0.95),
        retrieval=RetrievalThresholds(
            floor=0.30,
            margin=0.08,
            min_rerank_confidence=0.9,
        ),
        incident=IncidentThresholds(
            similarity=0.85,
            window_minutes=15,
            min_count=5,
            sigma_multiplier=3.0,
            resolve_target_minutes=240,
            auto_close_after_days=7,
        ),
        fewshot=FewshotThresholds(
            max_per_category=5, ttl_days=90, min_diversity=0.3, require_user_confirmed=True
        ),
        budget=BudgetThresholds(
            max_latency_sec=30,
            daily_cost_ceiling_usd=50,
        ),
        alerts=AlertThresholds(
            reviewer_approve_rate_max=0.95,
            reviewer_median_time_min_sec=10,
            override_rate_delta_max=0.05,
            trust_score_drift_max=0.10,
            trust_score_std_min=0.08,
        ),
        classification=ClassificationThresholds(min_confidence=0.65),
        clarification=ClarificationThresholds(
            max_rounds=1, wait_minutes=60, option_margin=0.1, max_options=5
        ),
        masking=MaskingThresholds(ner_max_share=0.5),
        lifecycle=LifecycleThresholds(max_chain_depth=5, action_max_attempts=3),
        access_denied=AccessDeniedThresholds(audit_window_seconds=60),
        pii_reveal=PiiRevealThresholds(max_per_user_per_hour=20, display_seconds=60),
        identity=IdentityThresholds(
            sync_interval_minutes=5,
            local_max_failures=5,
            local_failure_window_minutes=15,
            local_lockout_minutes=15,
            max_break_glass_accounts=2,
            sync_failures_before_alert=3,
        ),
        notifications=NotificationThresholds(
            max_attempts=5, stuck_after_sec=120, in_app_retention_days=90
        ),
        assignment=AssignmentThresholds(reassign_note_min_chars=10),
        sla=SlaThresholds(
            warn_at_percent=75,
            escalate_at_percent=125,
            holidays_reminder_month_day="12-01",
            tier_floor={"enterprise": "P2", "business": "P3", "standard": "P3"},
        ),
        requester=RequesterThresholds(
            conversation_idle_minutes=30,
            max_prior_turns=6,
            answer_excerpt_chars=300,
            reopen_window_days=7,
            list_resolved_days=30,
            auto_close_after_business_days=5,
            low_rating_at_most=2,
        ),
        security=SecurityThresholds(
            group_window_minutes=60,
            access_denied_burst=20,
            access_denied_window_minutes=10,
            ack_business_minutes={"critical": 60, "high": 240, "medium": 570},
        ),
        kb_gaps=KbGapsThresholds(
            window_days=28,
            cluster_similarity=0.8,
            min_cluster_size=3,
            update_similarity=0.65,
            dismiss_days=90,
        ),
        reports=ReportsThresholds(
            min_decisions_for_flag=20,
            list_page_size=50,
            gap_closure_weeks=4,
            window_days=30,
            kb_weeks=8,
            rollout_days=14,
        ),
        access=AccessThresholds(
            department_max_depth=6,
            mover_review_days=14,
            expiry_notice_hours=48,
            review_default_days=14,
            review_reminder_days=3,
            import_max_rows=2000,
        ),
        agent=AgentThresholds(
            max_steps=8,
            max_tool_calls_per_turn=6,
            max_model_tokens_per_turn=48000,
            max_read_calls_per_turn=16,
            max_free_reads_per_step=50,
            console_max_steps=20,
            console_max_model_tokens_per_turn=200000,
            token_ttl_seconds=300,
            confirm_ttl_minutes=30,
            draft_ttl_hours=72,
            max_earlier_turns=6,
            conversation_idle_minutes=30,
            history_limit=20,
            max_choices=8,
            max_handoff_summary_chars=500,
            min_decision_confidence=None,
            min_choice_confidence=0.5,
            min_answered_confidence=0.5,
            max_guard_refusals=2,
        ),
        infra=InfraThresholds(
            max_range_hours=168,
            min_step_seconds=15,
            max_series=200,
            max_log_docs=100,
            max_spans=500,
            max_result_bytes=24000,
            max_selectors=10,
            max_regex_kib=256,
            max_regex_matchers=10,
            max_future_minutes=5,
        ),
        cues=CuesThresholds(
            lookback_minutes=60,
            max_resources=3,
            overview_top=3,
            step_seconds=60,
            log_lines=3,
            max_points=120,
            overview_points=12,
        ),
    )
    base.update(overrides)
    return Thresholds(**base)


TH = make_thresholds()


def category(slug: str, **overrides) -> CategoryMeta:
    base: dict[str, Any] = dict(
        slug=slug,
        description=f"{slug} tickets",
        is_security=slug == "security",
        is_routable=True,
        version=1,
    )
    base.update(overrides)
    return CategoryMeta(**base)


SEEDED = ("access", "hardware", "network", "other", "security", "software")
CATEGORIES = CategorySet(categories=tuple(category(s) for s in SEEDED))


def good_signals(**overrides) -> TrustSignals:
    s = TrustSignals(
        retrieval=RetrievalSignals(
            rerank_top1=0.9,
            rerank_margin=0.3,
            docs_above_floor=3,
            rerank_confidence=0.95,
            rerank_total=0.95,
        ),
        generation=GenerationSignals(
            quote_match_ratio=1.0,
            quote_source_in_topk=True,
            quote_applicable=True,
            clarify_options_in_topk=False,
            negation_consistent=True,
            cited_is_rerank_choice=True,
        ),
        policy=PolicySignals(
            kb_auto_reply_allowed=True,
            kb_risk_tier="low",
            pii_level=PIILevel.ROUTINE,
            injection_detected=False,
            mass_incident=False,
        ),
        classification=ClassificationSignals(category_choice="network", category_confidence=0.9),
    )
    for path, value in overrides.items():
        group, field = path.split(".")
        setattr(getattr(s, group), field, value)
    return s


def kb(**overrides) -> KBArticleMeta:
    base: dict[str, Any] = dict(
        id=UUID(int=1),
        slug="identity-center.resetpassword-accessportal",
        category="access",
        auto_reply_allowed=True,
        risk_tier="low",
    )
    base.update(overrides)
    return KBArticleMeta(**base)


def auto_reply_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="auto_reply",
        kb_slug="identity-center.resetpassword-accessportal",
        verbatim_quote="0123456789 verbatim quote text",
        answer_draft="draft",
        self_confidence=90,
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=AutoReplyProposal(**base))


def route_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="route_to_team",
        rationale="r",
        self_confidence=90,
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=RouteProposal(**base))


def runbook_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="runbook",
        runbook_id="RB-1",
        draft_payload={"a": 1},
        self_confidence=99,
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=RunbookProposal(**base))


# ── Hard gates ──────────────────────────────────────────────────────────


def test_injection_blocks_and_alerts_security():
    signals = good_signals(**{"policy.injection_detected": True})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.BLOCK
    assert d.reason_code is ReasonCode.INJECTION_DETECTED
    assert d.alert_security is True


def test_pii_critical_blocks_and_alerts_security():
    signals = good_signals(**{"policy.pii_level": PIILevel.CRITICAL})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.BLOCK
    assert d.reason_code is ReasonCode.PII_CRITICAL
    assert d.alert_security is True


def test_mass_incident_escalates_before_mask_failed_check():
    # Both mass_incident AND mask_failed are true — mass_incident must win,
    # because it's checked first (spec §8, ordering is load-bearing).
    signals = good_signals(
        **{"policy.mass_incident": True, "policy.pii_level": PIILevel.MASK_FAILED}
    )
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.ESCALATE
    assert d.reason_code is ReasonCode.MASS_INCIDENT


def test_mask_failed_goes_to_mask_failed_queue_priority_1():
    signals = good_signals(**{"policy.pii_level": PIILevel.MASK_FAILED})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.PII_MASK_FAILED
    assert d.queue is not None
    assert d.queue.value == "mask_failed"
    assert d.priority == 1


@pytest.mark.parametrize("reason", sorted(AGENT_HANDOFF_REASONS))
def test_router_sends_agent_handoff_to_hitl_with_its_reason(reason):
    """FR-F15-017: perfect signals and a perfect proposal still go to a person."""
    signals = good_signals(**{"policy.agent_handoff_reason": reason.value})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is reason
    assert d.queue is not None
    assert d.queue.value == "low_confidence"


@pytest.mark.parametrize(
    ("policy", "branch", "reason"),
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.HITL, ReasonCode.PII_MASK_FAILED),
    ],
)
def test_each_earlier_gate_still_wins_over_an_agent_handoff(policy, branch, reason):
    signals = good_signals(**{**policy, "policy.agent_handoff_reason": "agent_mask_failed"})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert (d.branch, d.reason_code) == (branch, reason)


def test_an_agent_handoff_wins_over_every_later_check():
    """The reason survives a ticket the triage graph refused or could not propose for."""
    signals = good_signals(
        **{"retrieval.rerank_total": 0.0, "policy.agent_handoff_reason": "agent_tool_failed"}
    )
    d = Router(TH).route(signals, None, None, CATEGORIES)
    assert d.reason_code is ReasonCode.AGENT_TOOL_FAILED


def test_router_decision_unchanged_without_agent_handoff():
    signals = good_signals()
    assert signals.policy.agent_handoff_reason is None
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.AUTO_REPLY


def test_every_agent_handoff_reason_is_an_agent_reason_code():
    """The router's set, the signals' Literal and the agent codes agree; a turn whose token was
    refused opens no ticket."""
    agent_codes = {r.value for r in ReasonCode if r.value.startswith("agent_")}
    assert {r.value for r in AGENT_HANDOFF_REASONS} == agent_codes - {
        "agent_token_refused",
        "agent_off",
        "agent_conversation_ended",
    }
    assert set(get_args(AgentHandoffReason)) == {r.value for r in AGENT_HANDOFF_REASONS}


def test_an_unknown_handoff_reason_is_refused_when_the_signals_are_built():
    with pytest.raises(ValidationError):
        good_signals().policy.model_validate(
            {**good_signals().policy.model_dump(), "agent_handoff_reason": "all_checks_passed"}
        )


def test_no_proposal_is_schema_invalid():
    d = Router(TH).route(good_signals(), None, kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.SCHEMA_INVALID


def test_insufficient_context_is_retrieval_floor():
    proposal = LLMProposalEnvelope(
        root=InsufficientContext(proposed_intent="insufficient_context", missing_information="x")
    )
    d = Router(TH).route(good_signals(), proposal, kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_below_retrieval_floor():
    signals = good_signals(**{"retrieval.rerank_total": 0.2})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_a_split_choice_with_a_high_total_clears_the_floor():
    """Checks that the floor reads Jev's passages' total, not its top-1:
    an ambiguous ticket splits probability between readings."""

    signals = good_signals(**{"retrieval.rerank_top1": 0.25, "retrieval.rerank_total": 0.8})
    d = Router(TH).route(signals, clarify_proposal(), kb(), CATEGORIES)
    assert d.reason_code is not ReasonCode.RETRIEVAL_FLOOR


def test_a_total_left_at_its_default_is_below_the_floor():
    """Checks that signals from a run that never reported Jev's total are refused."""

    signals = good_signals()
    signals.retrieval = RetrievalSignals(rerank_top1=0.9, rerank_margin=0.3, docs_above_floor=3)
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


# ── Auto-reply branch ────────────────────────────────────────────────────


def test_auto_reply_requires_kb_present():
    d = Router(TH).route(good_signals(), auto_reply_proposal(), None, CATEGORIES)
    assert d.reason_code is ReasonCode.KB_NOT_AUTHORIZED


def test_auto_reply_requires_kb_flag_true():
    d = Router(TH).route(
        good_signals(), auto_reply_proposal(), kb(auto_reply_allowed=False), CATEGORIES
    )
    assert d.reason_code is ReasonCode.KB_NOT_AUTHORIZED


def test_auto_reply_quote_source_must_be_in_topk():
    signals = good_signals(**{"generation.quote_source_in_topk": False})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.QUOTE_SOURCE_MISMATCH


def test_auto_reply_quote_match_ratio_below_threshold():
    signals = good_signals(**{"generation.quote_match_ratio": 0.5})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.QUOTE_INVALID


def test_auto_reply_negation_mismatch():
    signals = good_signals(**{"generation.negation_consistent": False})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.NEGATION_MISMATCH


def test_auto_reply_citing_a_page_jev_did_not_choose_goes_to_a_human():
    signals = good_signals(**{"generation.cited_is_rerank_choice": False})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RERANK_DISAGREES


def test_auto_reply_below_min_rerank_confidence_goes_to_a_human():
    signals = good_signals(**{"retrieval.rerank_confidence": 0.89})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RERANK_LOW_CONFIDENCE


def test_auto_reply_at_min_rerank_confidence_passes():
    signals = good_signals(**{"retrieval.rerank_confidence": 0.9})
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.AUTO_REPLY


def test_rerank_signals_left_at_their_defaults_never_auto_reply():
    """Checks that signals from a run that never reported Jev's choice (an
    older ai-engine, or a degraded run) do not auto-reply."""

    signals = good_signals()
    signals.retrieval = RetrievalSignals(
        rerank_top1=0.9, rerank_margin=0.3, docs_above_floor=3, rerank_total=0.95
    )
    signals.generation = GenerationSignals(
        quote_match_ratio=1.0, quote_source_in_topk=True, negation_consistent=True
    )
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RERANK_DISAGREES

    signals.generation.cited_is_rerank_choice = True
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.RERANK_LOW_CONFIDENCE


def test_jev_choosing_none_is_retrieval_floor_not_schema_invalid():
    """Checks that a `none` rerank choice above the floor, with no proposal
    since no LLM ran, reports the floor."""

    signals = good_signals(**{"retrieval.rerank_chose_none": True})
    d = Router(TH).route(signals, None, kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_auto_route_needs_no_rerank_agreement():
    signals = good_signals(
        **{"generation.cited_is_rerank_choice": False, "retrieval.rerank_confidence": 0.0}
    )
    d = Router(TH).route(signals, route_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE


def test_auto_reply_trust_below_auto_threshold():
    # Retrieval barely clears the floor gate and every signal NOT already
    # forced true by an earlier boolean gate (quote_match/quote_source/
    # negation must pass to get this far) is at its weakest — this is the
    # worst case that still reaches the trust check at all.
    signals = good_signals(
        **{
            "retrieval.rerank_top1": 0.45,
            "retrieval.rerank_margin": 0.0,
            "retrieval.docs_above_floor": 0,
        }
    )
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.reason_code is ReasonCode.TRUST_BELOW_AUTO


def test_auto_reply_all_checks_pass():
    d = Router(TH).route(good_signals(), auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.AUTO_REPLY
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED
    assert d.kb_slug == "identity-center.resetpassword-accessportal"
    assert d.trust is not None


@pytest.mark.parametrize("pool_size", [0, 10, 300])
def test_pool_size_never_changes_the_branch(pool_size):
    d = Router(TH).route(
        good_signals(**{"retrieval.pool_size": pool_size}),
        auto_reply_proposal(),
        kb(),
        CATEGORIES,
    )
    assert d.branch is Branch.AUTO_REPLY
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED


# ── Runbook: ALWAYS HITL, no threshold escape hatch (ADR-0006) ─────────


def test_runbook_always_hitl_even_with_perfect_signals():
    d = Router(TH).route(good_signals(), runbook_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.queue is not None
    assert d.queue.value == "runbook_approval"
    assert d.draft_payload == {"a": 1}


def test_runbook_hitl_even_with_no_kb_at_all():
    # Runbooks don't need KB authorization — they need human approval,
    # unconditionally, regardless of KB state.
    d = Router(TH).route(good_signals(), runbook_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.queue is not None
    assert d.queue.value == "runbook_approval"


# ── Auto-route branch ────────────────────────────────────────────────────


def test_auto_route_without_a_jev_category_goes_to_a_human():
    """A run where Jev was never asked (refused at the injection guard, or
    degraded) has no category to route on. The LLM's is not a fallback."""
    signals = good_signals()
    signals.classification = ClassificationSignals(category_choice=None, category_confidence=0.0)
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_LOW_CONFIDENCE


def test_auto_route_below_min_confidence_goes_to_a_human():
    signals = good_signals(**{"classification.category_confidence": 0.64})
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_LOW_CONFIDENCE


def test_auto_route_at_min_confidence_routes():
    """The threshold is inclusive: `min_confidence` itself is enough."""
    signals = good_signals(**{"classification.category_confidence": 0.65})
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE


def test_auto_route_goes_to_jevs_category():
    """ADR-0017: the team a ticket is routed to is Jev's choice; the
    proposal carries no category since propose.v8."""
    signals = good_signals(**{"classification.category_choice": "hardware"})
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "hardware"


def test_auto_reply_needs_no_jev_confidence():
    """An auto-reply takes its KB page's category, not Jev's: an unsure Jev
    must not add human work where the category isn't used."""
    signals = good_signals()
    signals.classification = ClassificationSignals(category_choice=None, category_confidence=0.0)
    d = Router(TH).route(signals, auto_reply_proposal(), kb(), CATEGORIES)
    assert d.branch is Branch.AUTO_REPLY


def test_auto_route_trust_below_route_threshold():
    # Everything — including the quote-related fields, which RouteProposal
    # never checks — is at its weakest.
    signals = good_signals(
        **{
            "retrieval.rerank_top1": 0.45,
            "retrieval.rerank_margin": 0.0,
            "retrieval.docs_above_floor": 0,
            "generation.quote_match_ratio": 0.0,
            "generation.quote_source_in_topk": False,
            "generation.negation_consistent": False,
        }
    )
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.reason_code is ReasonCode.TRUST_BELOW_ROUTE


def test_auto_route_all_checks_pass():
    d = Router(TH).route(good_signals(), route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED
    assert d.category == "network"


# ── The category set (ADR-0049) ──────────────────────────────────────────


@pytest.mark.parametrize(
    "categories",
    [
        CategorySet(categories=()),
        CategorySet(categories=tuple(category(s, is_security=False) for s in SEEDED)),
        CategorySet(categories=(*CATEGORIES.categories, category("billing", description="  "))),
    ],
    ids=["empty", "no_security_category", "a_blank_description"],
)
def test_an_unusable_set_goes_to_a_human(categories):
    """A set with no security category, or a category Jev is told nothing about, is unusable."""
    d = Router(TH).route(good_signals(), route_proposal(), None, categories)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_SET_INVALID


def test_a_choice_outside_the_set_goes_to_a_human():
    """A category no row describes has no team, no rule and no flags."""
    signals = good_signals(**{"classification.category_choice": "billing"})
    d = Router(TH).route(signals, route_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_SET_INVALID


@pytest.mark.parametrize(
    "policy, branch, reason",
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.HITL, ReasonCode.PII_MASK_FAILED),
        (
            {"policy.agent_handoff_reason": "agent_step_limit"},
            Branch.HITL,
            ReasonCode.AGENT_STEP_LIMIT,
        ),
    ],
    ids=["injection", "pii_critical", "mass_incident", "mask_failed", "agent_handoff"],
)
def test_an_unusable_set_still_lets_the_hard_gates_decide_first(policy, branch, reason):
    d = Router(TH).route(good_signals(**policy), route_proposal(), None, CategorySet(categories=()))
    assert d.branch is branch
    assert d.reason_code is reason


def test_a_degraded_run_with_no_gate_failed_keeps_its_own_reason():
    d = Router(TH).degraded(good_signals(), ReasonCode.EMBEDDING_UNAVAILABLE)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.EMBEDDING_UNAVAILABLE
    assert d.gate_failed == ReasonCode.EMBEDDING_UNAVAILABLE.value
    assert d.queue is ReviewQueue.LOW_CONFIDENCE


@pytest.mark.parametrize(
    "policy, branch, reason",
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.HITL, ReasonCode.PII_MASK_FAILED),
        (
            {"policy.agent_handoff_reason": "agent_step_limit"},
            Branch.HITL,
            ReasonCode.AGENT_STEP_LIMIT,
        ),
    ],
    ids=["injection", "pii_critical", "mass_incident", "mask_failed", "agent_handoff"],
)
def test_a_degraded_run_does_not_hide_a_hard_gate(policy, branch, reason):
    d = Router(TH).degraded(good_signals(**policy), ReasonCode.AI_ENGINE_UNAVAILABLE)
    assert d.branch is branch
    assert d.reason_code is reason
    assert d.alert_security is (branch is Branch.BLOCK)


def test_a_route_into_a_category_not_routable_goes_to_a_human():
    categories = CategorySet(
        categories=tuple(category(s, is_routable=s != "network") for s in SEEDED)
    )
    d = Router(TH).route(good_signals(), route_proposal(), None, categories)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_NOT_ROUTABLE


def test_a_category_not_routable_still_allows_an_auto_reply():
    """An auto-reply's category is its page's; `is_routable` gates routing only."""
    categories = CategorySet(categories=tuple(category(s, is_routable=False) for s in SEEDED))
    d = Router(TH).route(good_signals(), auto_reply_proposal(), kb(), categories)
    assert d.branch is Branch.AUTO_REPLY


def test_a_seventh_category_routes_once_it_is_in_the_set():
    categories = CategorySet(categories=(*CATEGORIES.categories, category("billing")))
    signals = good_signals(**{"classification.category_choice": "billing"})
    d = Router(TH).route(signals, route_proposal(), None, categories)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "billing"


def test_clarify_security_reads_the_flag_not_the_slug():
    """A security category by another slug is held; `security` without the flag is not."""
    categories = CategorySet(
        categories=(
            *(category(s, is_security=False) for s in SEEDED),
            category("secops", is_security=True),
        )
    )
    held = Router(TH).route(
        good_signals(
            **{
                "generation.clarify_options_in_topk": True,
                "classification.category_choice": "secops",
            }
        ),
        clarify_proposal(),
        None,
        categories,
    )
    plain = Router(TH).route(
        good_signals(
            **{
                "generation.clarify_options_in_topk": True,
                "classification.category_choice": "security",
            }
        ),
        clarify_proposal(),
        None,
        categories,
    )

    assert held.reason_code is ReasonCode.CLARIFY_SECURITY
    assert plain.branch is Branch.CLARIFY


def test_the_set_records_slugs_versions_and_flags_but_no_descriptions():
    """A decision is traced to the descriptions through the versions and the audit log."""
    assert CategorySet(categories=(category("network", version=3),)).as_used() == [
        {"slug": "network", "is_security": False, "is_routable": True, "version": 3}
    ]


# ── Router purity ─────────────────────────────────────────────────────


def test_route_is_deterministic_pure_function():
    s, p, k = good_signals(), auto_reply_proposal(), kb()
    d1 = Router(TH).route(s, p, k, CATEGORIES)
    d2 = Router(TH).route(s, p, k, CATEGORIES)
    assert d1.branch == d2.branch
    assert d1.reason_code == d2.reason_code


def test_refuse_before_llm_reports_retrieval_floor_not_schema_invalid():
    """When the graph refuses before calling the LLM (spec §6.2), there is
    no proposal to validate. The schema gate used to fire first and label
    that SCHEMA_INVALID — blaming malformed model output for what was
    really "the KB had nothing close enough". Same queue either way, so
    only the reason_code changed; but reason_code is what spec §4.1's
    "which reason sent the most tickets to review" is built on, and a
    gate that misreports its cause makes that dashboard quietly wrong."""
    signals = good_signals(**{"retrieval.rerank_total": 0.10})
    d = Router(TH).route(signals, None, None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_genuine_schema_failure_above_floor_still_reports_schema_invalid():
    """The reordering must not swallow real schema failures: retrieval
    cleared the floor, so an absent/invalid proposal is genuinely a
    generation problem."""
    signals = good_signals(**{"retrieval.rerank_top1": 0.90})
    d = Router(TH).route(signals, None, None, CATEGORIES)
    assert d.reason_code is ReasonCode.SCHEMA_INVALID


def test_unhandled_proposal_type_degrades_to_hitl_rather_than_falling_through():
    """The final fallthrough in route(): a proposal whose root matches none
    of the four known variants.

    Unreachable today — LLMProposal's discriminated union has exactly four
    members and each has its own branch above. It exists for the moment a
    fifth is added to the proposal union and someone forgets to extend this
    function. Without the fallthrough, route() would return None and
    core-api would crash on `.branch`; with it, the ticket degrades to a
    human with SCHEMA_INVALID.

    This is the "degrade toward humans" invariant applied to the router's
    own extensibility, and it is the one line keeping the 100% coverage
    gate in eval-gate.yml honest.
    """

    class _FutureProposal:
        """Stands in for a fifth union member that does not exist yet."""

    class _Envelope:
        root = _FutureProposal()

    d = Router(TH).route(good_signals(), _Envelope(), kb(), CATEGORIES)  # type: ignore[arg-type]

    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.SCHEMA_INVALID


# --- clarify (ADR-0016) --------------------------------------------------------


def clarify_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="clarify",
        proposed_question="Which password do you need to reset?",
        proposed_options=[
            "identity-center.resetpassword-accessportal",
            "iam.id_credentials_passwords_admin-change-user",
        ],
        rationale="the ticket names no system",
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=ClarificationProposal(**base))


def test_clarify_on_a_possible_security_incident_goes_to_a_human():
    """A possible incident never waits on a requester's answer, whatever
    else checks out."""
    d = Router(TH).route(
        good_signals(
            **{
                "generation.clarify_options_in_topk": True,
                "classification.category_choice": "security",
            }
        ),
        clarify_proposal(),
        None,
        CATEGORIES,
    )
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CLARIFY_SECURITY


def test_clarify_security_needs_no_confidence():
    """A possible incident goes to a human even when Jev is unsure: the
    security rule comes before the confidence gate."""
    d = Router(TH).route(
        good_signals(
            **{
                "generation.clarify_options_in_topk": True,
                "classification.category_choice": "security",
                "classification.category_confidence": 0.3,
            }
        ),
        clarify_proposal(),
        None,
        CATEGORIES,
    )
    assert d.reason_code is ReasonCode.CLARIFY_SECURITY


def test_clarify_on_a_category_jev_is_unsure_of_goes_to_a_human():
    d = Router(TH).route(
        good_signals(
            **{
                "generation.clarify_options_in_topk": True,
                "classification.category_confidence": 0.5,
            }
        ),
        clarify_proposal(),
        None,
        CATEGORIES,
    )
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CATEGORY_LOW_CONFIDENCE


def test_clarify_with_options_not_shown_goes_to_a_human():
    """The default of the signal: a question between pages the model never
    saw is not asked. Also covers rows and runs where validation didn't run."""
    d = Router(TH).route(good_signals(), clarify_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CLARIFY_OPTIONS_NOT_SHOWN


def test_clarify_passes_hard_gates_first():
    """An injection that proposes a question is still blocked."""
    d = Router(TH).route(
        good_signals(
            **{"policy.injection_detected": True, "generation.clarify_options_in_topk": True}
        ),
        clarify_proposal(),
        None,
        CATEGORIES,
    )
    assert d.branch is Branch.BLOCK


def test_clarify_needs_no_trust_and_lands_in_the_clarification_queue():
    """Low trust doesn't stop a question: asking grants nothing (ADR-0016).
    The decision names the queue a person asks it from."""
    signals = good_signals(
        **{
            "generation.clarify_options_in_topk": True,
            "retrieval.rerank_top1": 0.31,
            "retrieval.rerank_margin": 0.0,
        }
    )
    d = Router(TH).route(signals, clarify_proposal(), None, CATEGORIES)
    assert d.branch is Branch.CLARIFY
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED
    assert d.queue is ReviewQueue.CLARIFICATION
    # Jev's category (good_signals: network), not the proposal's (access).
    assert d.category == "network"
    assert d.trust is None


# --- the round cap (ADR-0023) ------------------------------------------------


def test_clarify_after_the_requester_answered_goes_to_a_human():
    signals = good_signals(
        **{"generation.clarify_options_in_topk": True, "policy.clarifications_asked": 1}
    )
    d = Router(TH).route(signals, clarify_proposal(), None, CATEGORIES)
    assert d.branch is Branch.HITL
    assert d.reason_code is ReasonCode.CLARIFY_ROUND_CAP
    assert d.queue is ReviewQueue.CLARIFICATION


def test_no_rounds_allowed_means_no_question_is_ever_asked():
    signals = good_signals(**{"generation.clarify_options_in_topk": True})
    th = make_thresholds(
        clarification=ClarificationThresholds(
            max_rounds=0, wait_minutes=60, option_margin=0.1, max_options=5
        )
    )
    d = Router(th).route(signals, clarify_proposal(), None, CATEGORIES)
    assert d.reason_code is ReasonCode.CLARIFY_ROUND_CAP


@pytest.mark.parametrize(
    "proposal, branch",
    [(auto_reply_proposal(), Branch.AUTO_REPLY), (route_proposal(), Branch.AUTO_ROUTE)],
    ids=["auto_reply", "auto_route"],
)
def test_an_answered_question_does_not_change_other_branches(proposal, branch):
    signals = good_signals(**{"policy.clarifications_asked": 1})
    d = Router(TH).route(signals, proposal, kb(), CATEGORIES)
    assert d.branch is branch


def test_security_beats_the_round_cap():
    signals = good_signals(
        **{
            "classification.category_choice": "security",
            "generation.clarify_options_in_topk": True,
            "policy.clarifications_asked": 1,
        }
    )
    d = Router(TH).route(signals, clarify_proposal(), None, CATEGORIES)
    assert d.reason_code is ReasonCode.CLARIFY_SECURITY
