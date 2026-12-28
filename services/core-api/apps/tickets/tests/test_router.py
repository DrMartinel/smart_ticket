"""
Router.route() branch coverage — spec §8.1's first requirement is that
this function is testable end to end without DB/LLM/network. These tests
hold that promise: no django_db marker needed anywhere in this file.
"""

from typing import Any, get_args


from datetime import UTC, datetime
import pytest
from pydantic import ValidationError

from apps.tickets.domain.router import (
    AGENT_HANDOFF_REASONS,
    AGENT_ROUTABLE_HANDOFFS,
    AGENT_SECURITY_HANDOFFS,
    Branch,
    CategoryMeta,
    CategorySet,
    ReasonCode,
    ReviewQueue,
    Router,
)
from config.settings.base import (
    EnrichmentThresholds,
    HelpBoxThresholds,
    AccessDeniedThresholds,
    AssignmentThresholds,
    AlertThresholds,
    BudgetThresholds,
    ClassificationThresholds,
    FewshotThresholds,
    IdentityThresholds,
    NotificationThresholds,
    IncidentThresholds,
    LifecycleThresholds,
    MaskingThresholds,
    PiiRevealThresholds,
    RetrievalThresholds,
    RequesterThresholds,
    KbGapsThresholds,
    ReportsThresholds,
    AccessThresholds,
    AgentThresholds,
    CuesThresholds,
    EventsThresholds,
    SolvedBeforeThresholds,
    BriefThresholds,
    PlansThresholds,
    ReplyDraftThresholds,
    InfraThresholds,
    SecurityThresholds,
    SlaThresholds,
    TagTuningThresholds,
    Thresholds,
)
from apps.tickets.domain.patterns import PIILevel
from infrastructure.dtos import (
    AgentHandoffReason,
    ClassificationSignals,
    EngineSignals,
    InsufficientContext,
    LLMProposalEnvelope,
    PolicySignals,
    RetrievalSignals,
    NoRunbookProposal,
    RunbookProposal,
    TagScoreOut,
    TrustSignals,
)


def make_thresholds(**overrides) -> Thresholds:
    base: dict[str, Any] = dict(
        version="test",
        calibration_source="test",
        retrieval=RetrievalThresholds(
            floor=0.30,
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
        ),
        classification=ClassificationThresholds(
            min_confidence=0.65, min_tag_score=0.65, max_tags=3
        ),
        masking=MaskingThresholds(ner_max_share=0.5, batch_max_texts=10, batch_max_chars=4000),
        lifecycle=LifecycleThresholds(
            max_chain_depth=5, action_max_attempts=3, idle_sweep_minutes=5
        ),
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
        assignment=AssignmentThresholds(reassign_note_min_chars=10, team_sweep_minutes=60),
        sla=SlaThresholds(
            warn_at_percent=75,
            escalate_at_percent=125,
            holidays_reminder_month_day="12-01",
            tier_floor={"enterprise": "P2", "business": "P3", "standard": "P3"},
        ),
        requester=RequesterThresholds(
            conversation_idle_minutes=30,
            max_prior_turns=6,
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
            insight_flow_days=14,
            insight_age_days=[1, 3, 7],
            insight_min_tickets=5,
            insight_factor=1.5,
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
            max_guard_refusals=2,
            max_actions_per_turn=3,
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
            recheck_cooldown_seconds=30,
            recheck_window_minutes=15,
        ),
        help_box=HelpBoxThresholds(max_per_hour=10),
        enrichment=EnrichmentThresholds(
            changes_lookback_minutes=120,
            max_changes=10,
            history_days=7,
            console_lines=50,
            max_events=100,
            failure_burst=10,
            quota_near_ratio=0.9,
        ),
        events=EventsThresholds(
            retention_days=90,
            dispatch_attempts=5,
        ),
        solved_before=SolvedBeforeThresholds(
            min_similarity=0.75,
            close_similarity=0.85,
            window_days=365,
            max_shown=5,
            excerpt_chars=600,
        ),
        brief=BriefThresholds(
            min_items=3,
            long_thread_items=10,
            max_input_items=60,
            head_items=5,
            max_item_chars=1500,
            max_lines_per_section=5,
            max_line_chars=300,
        ),
        reply_draft=ReplyDraftThresholds(
            max_input_items=40,
            head_items=3,
            max_item_chars=1500,
            max_kb_passages=4,
            max_cues=6,
            max_similar=3,
            max_statements=5,
            max_questions=4,
            max_line_chars=400,
            max_per_person_per_hour=10,
            link_window_minutes=240,
        ),
        tag_tuning=TagTuningThresholds(
            min_target_cases=10,
            min_other_cases=20,
            max_wording_cases=60,
            ready_f1=0.85,
            faulty_tags_from=datetime(2026, 12, 7, tzinfo=UTC),
            faulty_tags_until=datetime(2026, 12, 24, tzinfo=UTC),
        ),
        plans=PlansThresholds(
            recent_run_minutes=60,
            max_cue_age_minutes=15,
            stop_lookback_days=30,
            recheck_delay_seconds=120,
            shadow_days=14,
            goal_check_timeout_minutes=30,
            max_failures_in_a_row=3,
            min_precision=1.0,
            min_true_fires=5,
            min_counterexamples=10,
            min_shadow_results=20,
            min_predicate_impact=5,
            max_predicates=8,
            max_rounds=3,
            holdout_fraction=0.2,
            validation_fraction=0.2,
            history_days=180,
            max_cases=2000,
            max_failures_shown=20,
            max_successes_shown=20,
            min_covered_starts=5,
            min_runs_to_draft=25,
            loop_timeout_minutes=120,
            loop_late_minutes=5,
            bounds={"no_error_lines": 0},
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


SEEDED = ("access", "billing", "compute", "network", "other", "platform", "security", "storage")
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
        policy=PolicySignals(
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


def route_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="no_runbook",
        rationale="r",
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=NoRunbookProposal(**base))


def runbook_proposal(**overrides) -> LLMProposalEnvelope:
    base: dict[str, Any] = dict(
        proposed_intent="runbook",
        runbook_id="RB-1",
        draft_payload={"a": 1},
    )
    base.update(overrides)
    return LLMProposalEnvelope(root=RunbookProposal(**base))


# ── Hard gates ──────────────────────────────────────────────────────────


def test_injection_blocks_and_alerts_security():
    signals = good_signals(**{"policy.injection_detected": True})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.BLOCK
    assert d.reason_code is ReasonCode.INJECTION_DETECTED
    assert d.alert_security is True


def test_pii_critical_blocks_and_alerts_security():
    signals = good_signals(**{"policy.pii_level": PIILevel.CRITICAL})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.BLOCK
    assert d.reason_code is ReasonCode.PII_CRITICAL
    assert d.alert_security is True


def test_mass_incident_escalates_before_mask_failed_check():
    # Both mass_incident AND mask_failed are true — mass_incident must win,
    # because it's checked first (spec §8, ordering is load-bearing).
    signals = good_signals(
        **{"policy.mass_incident": True, "policy.pii_level": PIILevel.MASK_FAILED}
    )
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.ESCALATE
    assert d.reason_code is ReasonCode.MASS_INCIDENT


def test_security_holds_a_mask_failed_ticket():
    """ADR-0066: perfect signals never route text whose masking failed."""
    signals = good_signals(**{"policy.pii_level": PIILevel.MASK_FAILED})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code) == (Branch.BLOCK, ReasonCode.PII_MASK_FAILED)
    assert d.alert_security is True


@pytest.mark.parametrize("reason", sorted(AGENT_SECURITY_HANDOFFS))
def test_security_holds_every_unsafe_handoff(reason):
    signals = good_signals(**{"policy.agent_handoff_reason": reason.value})
    for d in (
        Router(TH).route(signals, route_proposal(), CATEGORIES),
        Router(TH).degraded(signals, ReasonCode.ALL_LLM_DOWN, CATEGORIES),
    ):
        assert (d.branch, d.reason_code, d.alert_security) == (Branch.BLOCK, reason, True)


def test_the_unsafe_handoffs_are_every_attack_and_masking_reason():
    """A new attack or personal-data reason must not route to a team by omission."""
    unsafe = {
        r for r in AGENT_HANDOFF_REASONS if any(w in r.value for w in ("injection", "mask", "pii"))
    }
    assert AGENT_SECURITY_HANDOFFS == unsafe


@pytest.mark.parametrize(
    "reason",
    sorted(AGENT_HANDOFF_REASONS - AGENT_ROUTABLE_HANDOFFS - AGENT_SECURITY_HANDOFFS),
)
def test_a_failed_handoff_routes_with_its_reason(reason):
    signals = good_signals(**{"policy.agent_handoff_reason": reason.value})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code, d.category) == (Branch.AUTO_ROUTE, reason, "network")


@pytest.mark.parametrize(
    ("policy", "branch", "reason"),
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.BLOCK, ReasonCode.PII_MASK_FAILED),
    ],
)
def test_each_earlier_gate_still_wins_over_an_agent_handoff(policy, branch, reason):
    signals = good_signals(**{**policy, "policy.agent_handoff_reason": "agent_mask_failed"})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code) == (branch, reason)


def test_an_agent_handoff_wins_over_every_later_check():
    """The reason survives a ticket the triage graph refused or could not propose for."""
    signals = good_signals(
        **{"retrieval.rerank_total": 0.0, "policy.agent_handoff_reason": "agent_tool_failed"}
    )
    d = Router(TH).route(signals, None, CATEGORIES)
    assert d.reason_code is ReasonCode.AGENT_TOOL_FAILED


def test_router_decision_unchanged_without_agent_handoff():
    signals = good_signals()
    assert signals.policy.agent_handoff_reason is None
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE


@pytest.mark.parametrize("reason", sorted(AGENT_ROUTABLE_HANDOFFS))
def test_a_confirmed_agent_handoff_routes_like_any_ticket(reason):
    """Checks that a hand-off the person confirmed reaches the owning team (ADR-0060)."""
    signals = good_signals(**{"policy.agent_handoff_reason": reason.value})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")


@pytest.mark.parametrize("reason", sorted(AGENT_ROUTABLE_HANDOFFS))
def test_a_confirmed_agent_handoff_records_an_unsure_category(reason):
    signals = good_signals(
        **{
            "policy.agent_handoff_reason": reason.value,
            "classification.category_confidence": 0.1,
        }
    )
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code) == (Branch.AUTO_ROUTE, ReasonCode.TAG_LOW_CONFIDENCE)


@pytest.mark.parametrize("reason", sorted(AGENT_ROUTABLE_HANDOFFS))
def test_a_confirmed_agent_handoff_proposing_a_runbook_routes_to_its_team(reason):
    signals = good_signals(**{"policy.agent_handoff_reason": reason.value})
    d = Router(TH).route(signals, runbook_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code, d.category) == (
        Branch.AUTO_ROUTE,
        ReasonCode.ALL_CHECKS_PASSED,
        "network",
    )


def test_only_the_confirmed_handoffs_count_as_nothing_gone_wrong():
    """Checks that only the two confirmed hand-offs carry no doubt (ADR-0060)."""
    assert AGENT_ROUTABLE_HANDOFFS == {ReasonCode.AGENT_NEEDS_STAFF, ReasonCode.AGENT_UNRESOLVED}
    assert AGENT_ROUTABLE_HANDOFFS < AGENT_HANDOFF_REASONS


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
    d = Router(TH).route(good_signals(), None, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.SCHEMA_INVALID


def test_insufficient_context_is_not_recorded_as_the_retrieval_floor():
    proposal = LLMProposalEnvelope(
        root=InsufficientContext(proposed_intent="insufficient_context", missing_information="x")
    )
    d = Router(TH).route(good_signals(), proposal, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.INSUFFICIENT_CONTEXT


def test_below_retrieval_floor():
    signals = good_signals(**{"retrieval.rerank_total": 0.2})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_a_split_choice_with_a_high_total_clears_the_floor():
    """Checks that the floor reads Jev's passages' total, not its top-1:
    an ambiguous ticket splits probability between readings."""

    signals = good_signals(**{"retrieval.rerank_top1": 0.25, "retrieval.rerank_total": 0.8})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.reason_code is not ReasonCode.RETRIEVAL_FLOOR


def test_a_total_left_at_its_default_is_below_the_floor():
    """Checks that signals from a run that never reported Jev's total are refused."""

    signals = good_signals()
    signals.retrieval = RetrievalSignals(rerank_top1=0.9, rerank_margin=0.3, docs_above_floor=3)
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_jev_choosing_none_is_retrieval_floor_not_schema_invalid():
    """Checks that a `none` rerank choice above the floor, with no proposal
    since no LLM ran, reports the floor."""

    signals = good_signals(**{"retrieval.rerank_chose_none": True})
    d = Router(TH).route(signals, None, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_auto_route_needs_no_rerank_agreement():
    signals = good_signals(**{"retrieval.rerank_confidence": 0.0})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE


@pytest.mark.parametrize("pool_size", [0, 10, 300])
def test_pool_size_never_changes_the_branch(pool_size):
    d = Router(TH).route(
        good_signals(**{"retrieval.pool_size": pool_size}),
        route_proposal(),
        CATEGORIES,
    )
    assert d.branch is Branch.AUTO_ROUTE
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED


# ── Runbook: advice for the resolver, never a review (ADR-0072) ─────────


def test_a_runbook_proposal_routes_to_its_team_without_a_review():
    d = Router(TH).route(good_signals(), runbook_proposal(), CATEGORIES)
    assert (d.branch, d.queue, d.category) == (Branch.AUTO_ROUTE, None, "network")


def test_a_runbook_proposal_never_carries_a_payload_to_run():
    """The decision holds nothing a worker could execute; the run is a person's."""
    d = Router(TH).route(good_signals(), runbook_proposal(), CATEGORIES)
    assert d.draft_payload is None


# ── Auto-route branch ────────────────────────────────────────────────────


def test_auto_route_without_a_jev_category_goes_to_the_fallback_team():
    """A run where Jev was never asked (refused at the injection guard, or
    degraded) has no tag to route on. The LLM's is not a fallback."""
    signals = good_signals()
    signals.classification = ClassificationSignals(category_choice=None, category_confidence=0.0)
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category, d.tags) == (Branch.AUTO_ROUTE, None, [])
    assert d.reason_code is ReasonCode.TAG_LOW_CONFIDENCE


def test_auto_route_below_min_confidence_still_routes():
    signals = good_signals(**{"classification.category_confidence": 0.64})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category, d.tags) == (Branch.AUTO_ROUTE, "network", ["network"])
    assert d.reason_code is ReasonCode.TAG_LOW_CONFIDENCE


def test_auto_route_at_min_confidence_routes():
    """The threshold is inclusive: `min_confidence` itself is enough."""
    signals = good_signals(**{"classification.category_confidence": 0.65})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE


def test_auto_route_goes_to_jevs_category():
    """ADR-0017: the team a ticket is routed to is Jev's choice; the
    proposal carries no category since propose.v8."""
    signals = good_signals(**{"classification.category_choice": "compute"})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "compute"


def test_weak_evidence_above_the_floor_carries_no_doubt():
    signals = good_signals(
        **{
            "retrieval.rerank_top1": 0.45,
            "retrieval.rerank_margin": 0.0,
            "retrieval.docs_above_floor": 0,
        }
    )
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED


def test_a_degraded_run_keeps_a_failed_handoffs_reason_and_jevs_category():
    signals = good_signals(**{"policy.agent_handoff_reason": "agent_step_limit"})
    d = Router(TH).degraded(signals, ReasonCode.ALL_LLM_DOWN, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert (d.reason_code, d.gate_failed) == (ReasonCode.AGENT_STEP_LIMIT, "all_llm_down")


@pytest.mark.parametrize(
    ("doubt", "reason", "expected_cat"),
    [
        ({"classification.category_confidence": 0.0}, ReasonCode.TAG_LOW_CONFIDENCE, "network"),
        ({"retrieval.rerank_total": 0.0}, ReasonCode.RETRIEVAL_FLOOR, "network"),
        (
            {"policy.agent_handoff_reason": "agent_tool_failed"},
            ReasonCode.AGENT_TOOL_FAILED,
            "network",
        ),
    ],
)
def test_a_doubt_on_a_runbook_proposal_is_recorded_like_any_other(doubt, reason, expected_cat):
    """ADR-0066, ADR-0072: the doubt is the reason, and the team is still the category's."""
    d = Router(TH).route(good_signals(**doubt), runbook_proposal(), CATEGORIES)
    assert (d.branch, d.reason_code, d.category) == (Branch.AUTO_ROUTE, reason, expected_cat)


def test_auto_route_all_checks_pass():
    d = Router(TH).route(good_signals(), route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.reason_code is ReasonCode.ALL_CHECKS_PASSED
    assert d.category == "network"


# ── The category set (ADR-0049) ──────────────────────────────────────────


@pytest.mark.parametrize(
    "categories",
    [
        CategorySet(categories=()),
        CategorySet(categories=tuple(category(s, is_security=False) for s in SEEDED)),
        CategorySet(categories=(*CATEGORIES.categories, category("facilities", description="  "))),
    ],
    ids=["empty", "no_security_category", "a_blank_description"],
)
def test_an_unusable_set_goes_to_the_fallback_team(categories):
    """A set with no security category, or a category Jev is told nothing about, is unusable."""
    d = Router(TH).route(good_signals(), route_proposal(), categories)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, None)
    assert d.reason_code is ReasonCode.CATEGORY_SET_INVALID


def test_a_choice_outside_the_set_goes_to_the_fallback_team():
    """A category no row describes has no team, no rule and no flags."""
    signals = good_signals(**{"classification.category_choice": "facilities"})
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, None)
    assert d.reason_code is ReasonCode.CATEGORY_SET_INVALID


@pytest.mark.parametrize(
    "policy, branch, reason",
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.BLOCK, ReasonCode.PII_MASK_FAILED),
        (
            {"policy.agent_handoff_reason": "agent_step_limit"},
            Branch.AUTO_ROUTE,
            ReasonCode.AGENT_STEP_LIMIT,
        ),
    ],
    ids=["injection", "pii_critical", "mass_incident", "mask_failed", "agent_handoff"],
)
def test_an_unusable_set_still_lets_the_hard_gates_decide_first(policy, branch, reason):
    d = Router(TH).route(good_signals(**policy), route_proposal(), CategorySet(categories=()))
    assert d.branch is branch
    assert d.reason_code is reason


def test_a_degraded_run_with_no_gate_failed_keeps_its_own_reason():
    d = Router(TH).degraded(good_signals(), ReasonCode.EMBEDDING_UNAVAILABLE, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.EMBEDDING_UNAVAILABLE
    assert d.gate_failed == ReasonCode.EMBEDDING_UNAVAILABLE.value


@pytest.mark.parametrize(
    "policy, branch, reason",
    [
        ({"policy.injection_detected": True}, Branch.BLOCK, ReasonCode.INJECTION_DETECTED),
        ({"policy.pii_level": PIILevel.CRITICAL}, Branch.BLOCK, ReasonCode.PII_CRITICAL),
        ({"policy.mass_incident": True}, Branch.ESCALATE, ReasonCode.MASS_INCIDENT),
        ({"policy.pii_level": PIILevel.MASK_FAILED}, Branch.BLOCK, ReasonCode.PII_MASK_FAILED),
        (
            {"policy.agent_handoff_reason": "agent_step_limit"},
            Branch.AUTO_ROUTE,
            ReasonCode.AGENT_STEP_LIMIT,
        ),
    ],
    ids=["injection", "pii_critical", "mass_incident", "mask_failed", "agent_handoff"],
)
def test_a_degraded_run_does_not_hide_a_hard_gate(policy, branch, reason):
    d = Router(TH).degraded(good_signals(**policy), ReasonCode.AI_ENGINE_UNAVAILABLE, CATEGORIES)
    assert d.branch is branch
    assert d.reason_code is reason
    assert d.alert_security is (branch is Branch.BLOCK)


def test_a_route_into_a_category_not_routable_goes_to_hitl_review():
    categories = CategorySet(
        categories=tuple(category(s, is_routable=s != "network") for s in SEEDED)
    )
    d = Router(TH).route(good_signals(), route_proposal(), categories)
    assert (d.branch, d.reason_code, d.queue, d.category, d.tags) == (
        Branch.HITL,
        ReasonCode.TAG_NOT_ROUTABLE,
        ReviewQueue.LOW_CONFIDENCE,
        "network",
        ["network"],
    )


@pytest.mark.parametrize(
    ("doubt", "reason"),
    [
        ({"retrieval.rerank_total": 0.0}, ReasonCode.RETRIEVAL_FLOOR),
        ({"classification.category_confidence": 0.1}, ReasonCode.TAG_NOT_ROUTABLE),
        ({"policy.agent_handoff_reason": "agent_tool_failed"}, ReasonCode.AGENT_TOOL_FAILED),
    ],
)
def test_a_doubt_does_not_route_a_category_held_back_from_routing(doubt, reason):
    categories = CategorySet(
        categories=tuple(category(s, is_routable=s != "network") for s in SEEDED)
    )
    d = Router(TH).route(good_signals(**doubt), route_proposal(), categories)
    assert (d.branch, d.reason_code, d.tags) == (Branch.HITL, reason, ["network"])


def test_a_degraded_run_does_not_route_a_category_held_back_from_routing():
    categories = CategorySet(
        categories=tuple(category(s, is_routable=s != "network") for s in SEEDED)
    )
    d = Router(TH).degraded(good_signals(), ReasonCode.ALL_LLM_DOWN, categories)
    assert (d.branch, d.reason_code) == (Branch.HITL, ReasonCode.ALL_LLM_DOWN)
    assert d.queue == "low_confidence"


def test_the_category_is_jevs_choice_not_the_highest_score():
    signals = good_signals()
    signals.classification = ClassificationSignals(
        category_choice="network",
        category_confidence=0.91,
        tags=[
            TagScoreOut(slug="network", score=0.91),
            TagScoreOut(slug="platform", score=0.97),
            TagScoreOut(slug="access", score=0.68),
        ],
    )
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "network"
    assert d.tags == ["network", "platform", "access"]


def test_an_extra_security_tag_does_not_replace_the_category():
    signals = good_signals()
    signals.classification = ClassificationSignals(
        category_choice="network",
        category_confidence=0.91,
        tags=[
            TagScoreOut(slug="network", score=0.91),
            TagScoreOut(slug="security", score=0.75),
        ],
    )
    d = Router(TH).route(signals, route_proposal(), CATEGORIES)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "network"
    assert d.tags == ["network", "security"]


def test_multitag_shadow_tag_sends_all_matched_tags_to_hitl():
    categories = CategorySet(
        categories=tuple(category(s, is_routable=s != "platform") for s in SEEDED)
    )
    signals = good_signals()
    signals.classification = ClassificationSignals(
        category_choice="network",
        category_confidence=0.91,
        tags=[
            TagScoreOut(slug="network", score=0.91),
            TagScoreOut(slug="platform", score=0.75),
        ],
    )
    d = Router(TH).route(signals, route_proposal(), categories)
    assert (d.branch, d.reason_code, d.queue, d.category, d.tags) == (
        Branch.HITL,
        ReasonCode.TAG_NOT_ROUTABLE,
        ReviewQueue.LOW_CONFIDENCE,
        "network",
        ["network", "platform"],
    )


def test_an_extra_category_routes_once_it_is_in_the_set():
    categories = CategorySet(categories=(*CATEGORIES.categories, category("facilities")))
    signals = good_signals(**{"classification.category_choice": "facilities"})
    d = Router(TH).route(signals, route_proposal(), categories)
    assert d.branch is Branch.AUTO_ROUTE
    assert d.category == "facilities"


def test_the_set_records_slugs_versions_and_flags_but_no_descriptions():
    """A decision is traced to the descriptions through the versions and the audit log."""
    assert CategorySet(categories=(category("network", version=3),)).as_used() == [
        {"slug": "network", "is_security": False, "is_routable": True, "version": 3}
    ]


# ── Router purity ─────────────────────────────────────────────────────


def test_an_unhandled_proposal_type_degrades_to_hitl():
    """Checks that a proposal kind the router has no branch for reaches a person, never a team."""

    class _FutureProposal:
        """Stands in for a union member that does not exist yet."""

    class _Envelope:
        root = _FutureProposal()

    d = Router(TH).route(good_signals(), _Envelope(), CATEGORIES)  # type: ignore[arg-type]

    assert (d.branch, d.reason_code) == (Branch.HITL, ReasonCode.SCHEMA_INVALID)


@pytest.mark.parametrize(
    "schema", [TrustSignals, EngineSignals, NoRunbookProposal, RunbookProposal, InsufficientContext]
)
def test_no_router_input_carries_the_llms_self_confidence(schema):
    """ADR-0003: the model's opinion of itself never reaches routing."""
    assert not [f for f in schema.model_fields if "confidence" in f and "self" in f]


def test_route_is_deterministic_pure_function():
    s, p = good_signals(), route_proposal()
    d1 = Router(TH).route(s, p, CATEGORIES)
    d2 = Router(TH).route(s, p, CATEGORIES)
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
    d = Router(TH).route(signals, None, CATEGORIES)
    assert (d.branch, d.category) == (Branch.AUTO_ROUTE, "network")
    assert d.reason_code is ReasonCode.RETRIEVAL_FLOOR


def test_genuine_schema_failure_above_floor_still_reports_schema_invalid():
    """The reordering must not swallow real schema failures: retrieval
    cleared the floor, so an absent/invalid proposal is genuinely a
    generation problem."""
    signals = good_signals(**{"retrieval.rerank_top1": 0.90})
    d = Router(TH).route(signals, None, CATEGORIES)
    assert d.reason_code is ReasonCode.SCHEMA_INVALID


# --- the round cap (ADR-0023) ------------------------------------------------
