"""
Switch Router — spec §8. The only module allowed to decide `Branch`
(ADR-0001). `Router` is pure: a frozen object built from the thresholds, with
no I/O, no side effects and no imported globals — `thresholds`, `kb` and the
category set are always passed in, which is what makes 100% branch coverage possible with plain
unit tests.

Hard gates run in a specific order (spec §8, table §8.1) and that order is
load-bearing: mass_incident is checked BEFORE anything duplicate-related,
because 40 identical tickets in 10 minutes is an outage, not spam to
dedupe. Runbook proposals always resolve to HITL with no trust threshold
that can skip it (ADR-0006).
"""

from __future__ import annotations

import uuid

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.trust_scorer import score as compute_trust
from infrastructure.dtos import (
    AutoReplyProposal,
    CategoryOption,
    ClarificationProposal,
    InsufficientContext,
    LLMProposalEnvelope,
    RouteProposal,
    RunbookProposal,
    TrustSignals,
)

if TYPE_CHECKING:
    # Type only: thresholds always arrive as a parameter, never read from
    # settings here (rule 1). Importing the settings module at runtime would
    # also be an import cycle, since settings loads before the apps.
    from config.settings.base import Thresholds


# --- The router's input and output types (spec §4.1, §8, §13) ------------
#
# Plain Pydantic and enums, no Django models, so router tests need no database.
# `ReasonCode` is a closed enum, never free text: that is what lets the
# dashboard answer "which reason sent the most tickets to HITL this week"
# with a GROUP BY instead of NLP over log lines.


class Branch(StrEnum):
    AUTO_REPLY = "auto_reply"
    AUTO_ROUTE = "auto_route"
    HITL = "hitl"
    BLOCK = "block"
    ESCALATE = "escalate"
    # Ask the requester which of the shown pages they mean (ADR-0016). A live
    # chat ticket asks the requester (ADR-0023); otherwise human review.
    CLARIFY = "clarify"


class ReasonCode(StrEnum):
    # hard gates
    INJECTION_DETECTED = "injection_detected"
    PII_CRITICAL = "pii_critical"
    PII_MASK_FAILED = "pii_mask_failed"
    SCHEMA_INVALID = "schema_invalid"
    MASS_INCIDENT = "mass_incident"
    RETRIEVAL_FLOOR = "retrieval_below_floor"
    # trust-based
    KB_NOT_AUTHORIZED = "kb_not_authorized"
    QUOTE_INVALID = "quote_invalid"
    QUOTE_SOURCE_MISMATCH = "quote_source_not_in_topk"
    NEGATION_MISMATCH = "negation_mismatch"
    # The auto-reply cites a page other than the one Jev chose, or Jev was
    # unsure of its choice (ADR-0026)
    RERANK_DISAGREES = "rerank_disagrees"
    RERANK_LOW_CONFIDENCE = "rerank_low_confidence"
    TRUST_BELOW_AUTO = "trust_below_auto_threshold"
    TRUST_BELOW_ROUTE = "trust_below_route_threshold"
    # Jev chose no category, or one it was unsure of (ADR-0017)
    CATEGORY_LOW_CONFIDENCE = "category_low_confidence"
    # The category set has no category, or no security category, or Jev chose
    # one outside it (ADR-0049)
    CATEGORY_SET_INVALID = "category_set_invalid"
    # Jev's category is one a manager hasn't made routable (ADR-0049)
    CATEGORY_NOT_ROUTABLE = "category_not_routable"
    # clarify (ADR-0016)
    CLARIFY_SECURITY = "clarify_security"
    CLARIFY_OPTIONS_NOT_SHOWN = "clarify_options_not_shown"
    # The requester already answered a question and the ticket is still
    # ambiguous: one question, then a human (ADR-0023).
    CLARIFY_ROUND_CAP = "clarify_round_cap"
    # degraded
    AI_ENGINE_UNAVAILABLE = "ai_engine_unavailable"
    EMBEDDING_UNAVAILABLE = "embedding_unavailable"
    BUDGET_EXCEEDED = "budget_exceeded"
    ALL_LLM_DOWN = "all_llm_down"  # the chat LLM call failed, for any reason
    # No longer produced — the circuit breaker was removed. Kept so review
    # items persisted before that still deserialize.
    CIRCUIT_OPEN = "circuit_open"
    # ok
    ALL_CHECKS_PASSED = "all_checks_passed"
    # The agent handed the person's request to a human (F15 §h.4)
    AGENT_STEP_LIMIT = "agent_step_limit"
    AGENT_TOOL_LIMIT = "agent_tool_limit"
    AGENT_BUDGET_EXCEEDED = "agent_budget_exceeded"
    AGENT_TOOL_FAILED = "agent_tool_failed"
    AGENT_TOOL_OUTCOME_UNKNOWN = "agent_tool_outcome_unknown"
    AGENT_INJECTION_DETECTED = "agent_injection_detected"
    AGENT_INJECTION_IN_RESULT = "agent_injection_in_result"
    AGENT_MODEL_UNAVAILABLE = "agent_model_unavailable"
    AGENT_SCHEMA_INVALID = "agent_schema_invalid"
    AGENT_TOKEN_REFUSED = "agent_token_refused"
    AGENT_OFF = "agent_off"
    AGENT_CONVERSATION_ENDED = "agent_conversation_ended"
    AGENT_MASK_FAILED = "agent_mask_failed"
    AGENT_PII_CRITICAL = "agent_pii_critical"
    AGENT_ENGINE_UNAVAILABLE = "agent_engine_unavailable"
    # The person asked the chat agent for a change none of their tools makes (F15 amendment)
    AGENT_NEEDS_STAFF = "agent_needs_staff"
    # Jev chose the agent's next step with a probability below the floor (ADR-0052)
    AGENT_DECISION_LOW_CONFIDENCE = "agent_decision_low_confidence"
    # The agent could not resolve the person's problem and offered a ticket (ADR-0053)
    AGENT_UNRESOLVED = "agent_unresolved"
    # The guard refused the agent's reply or change past its cap (ADR-0054)
    AGENT_GUARD_UNMET = "agent_guard_unmet"


AGENT_HANDOFF_REASONS = frozenset(
    {
        ReasonCode.AGENT_STEP_LIMIT,
        ReasonCode.AGENT_TOOL_LIMIT,
        ReasonCode.AGENT_BUDGET_EXCEEDED,
        ReasonCode.AGENT_TOOL_FAILED,
        ReasonCode.AGENT_TOOL_OUTCOME_UNKNOWN,
        ReasonCode.AGENT_INJECTION_DETECTED,
        ReasonCode.AGENT_INJECTION_IN_RESULT,
        ReasonCode.AGENT_MODEL_UNAVAILABLE,
        ReasonCode.AGENT_SCHEMA_INVALID,
        ReasonCode.AGENT_MASK_FAILED,
        ReasonCode.AGENT_PII_CRITICAL,
        ReasonCode.AGENT_ENGINE_UNAVAILABLE,
        ReasonCode.AGENT_NEEDS_STAFF,
        ReasonCode.AGENT_DECISION_LOW_CONFIDENCE,
        ReasonCode.AGENT_UNRESOLVED,
        ReasonCode.AGENT_GUARD_UNMET,
    }
)
"""The reasons a ticket the agent handed off may carry."""


class ReviewQueue(StrEnum):
    PII_VERIFY = "pii_verify"
    LOW_CONFIDENCE = "low_confidence"
    INJECTION = "injection"
    MASK_FAILED = "mask_failed"
    RUNBOOK_APPROVAL = "runbook_approval"
    CLARIFICATION = "clarification"


class RiskTier(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class KBArticleMeta(BaseModel):
    """The slice of a KB article the router needs. Authority lives here,
    not in anything the LLM says (ADR-0002)."""

    id: uuid.UUID
    slug: str
    category: str
    auto_reply_allowed: bool
    risk_tier: RiskTier


class CategoryMeta(BaseModel):
    """The slice of a `ticket_categories` row triage needs (ADR-0049)."""

    model_config = ConfigDict(frozen=True)

    slug: str
    description: str
    is_security: bool
    is_routable: bool
    version: int


class CategorySet(BaseModel):
    """The active categories a ticket is triaged against (ADR-0049)."""

    model_config = ConfigDict(frozen=True)

    categories: tuple[CategoryMeta, ...]

    def get(self, slug: str | None) -> CategoryMeta | None:
        """The category `slug`, if it is in the set."""
        return next((c for c in self.categories if c.slug == slug), None)

    def is_usable(self) -> bool:
        """Whether the set has a security category and every category says what it covers."""
        return any(c.is_security for c in self.categories) and all(
            c.description.strip() for c in self.categories
        )

    def options(self) -> list[CategoryOption]:
        """The categories as ai-engine offers them to Jev."""
        return [CategoryOption(slug=c.slug, description=c.description) for c in self.categories]

    def as_used(self) -> list[dict[str, Any]]:
        """What a routing decision records of the set: each category's slug, version and flags."""
        return [c.model_dump(exclude={"description"}) for c in self.categories]


class RoutingDecision(BaseModel):
    branch: Branch
    reason_code: ReasonCode
    reason_detail: str = ""
    gate_failed: str | None = None
    trust: float | None = None
    category: str | None = None
    kb_slug: str | None = None
    queue: ReviewQueue | None = None
    priority: int = 3
    draft_payload: dict[str, Any] | None = None
    alert_security: bool = False

    @classmethod
    def block(
        cls, reason_code: ReasonCode, *, detail: str = "", alert_security: bool = False
    ) -> RoutingDecision:
        """Builds a BLOCK decision."""

        return cls(
            branch=Branch.BLOCK,
            reason_code=reason_code,
            reason_detail=detail or reason_code.value,
            gate_failed=reason_code.value,
            alert_security=alert_security,
        )

    @classmethod
    def escalate(cls, reason_code: ReasonCode, *, detail: str = "") -> RoutingDecision:
        """Builds an ESCALATE decision."""

        return cls(
            branch=Branch.ESCALATE,
            reason_code=reason_code,
            reason_detail=detail or reason_code.value,
            gate_failed=reason_code.value,
        )

    @classmethod
    def hitl(
        cls,
        reason_code: ReasonCode,
        *,
        queue: str,
        detail: str = "",
        priority: int = 3,
        draft_payload: dict[str, Any] | None = None,
        gate_failed: str | None = None,
    ) -> RoutingDecision:
        """Builds a HITL decision for `queue`."""

        return cls(
            branch=Branch.HITL,
            reason_code=reason_code,
            reason_detail=detail or reason_code.value,
            gate_failed=gate_failed,
            queue=ReviewQueue(queue),
            priority=priority,
            draft_payload=draft_payload,
        )


@dataclass(frozen=True)
class Router:
    """Chooses the `Branch` for a ticket's signals and proposal, under `thresholds`."""

    thresholds: Thresholds

    def route(
        self,
        signals: TrustSignals,
        proposal: LLMProposalEnvelope | None,
        kb: KBArticleMeta | None,
        categories: CategorySet,
    ) -> RoutingDecision:
        """Chooses the branch for one ticket, against the active `categories`."""

        th = self.thresholds

        gated = self.hard_gate(signals)
        if gated is not None:
            return gated

        # A set with no security category or a blank description, or Jev's choice outside it
        # (ADR-0049).
        chosen = signals.classification.category_choice
        if not categories.is_usable() or (chosen is not None and categories.get(chosen) is None):
            return RoutingDecision.hitl(
                ReasonCode.CATEGORY_SET_INVALID, queue=ReviewQueue.LOW_CONFIDENCE.value, priority=2
            )

        # Retrieval floor is checked BEFORE the schema gate, because when the
        # graph refuses before ever calling the LLM (spec §6.2's
        # refuse-before-LLM edge) there is no proposal to validate — so the
        # schema gate would fire first and label the ticket SCHEMA_INVALID for
        # what was really "the KB had nothing close enough". Both land in the
        # same HITL queue, so this changes no behavior; what it fixes is the
        # reason_code, and reason_code is the entire basis for "which reason
        # sent the most tickets to review this week" (spec §4.1). A gate that
        # reports the wrong cause is worse than no gate, because the dashboard
        # built on it quietly lies.
        # retrieval.floor is on Jev's passages' total (ADR-0026).
        if (
            signals.retrieval.rerank_total < th.retrieval_floor
            or signals.retrieval.rerank_chose_none
        ):
            return RoutingDecision.hitl(
                ReasonCode.RETRIEVAL_FLOOR, queue=ReviewQueue.LOW_CONFIDENCE.value
            )

        # No proposal: the LLM's reply did not parse into one (or no LLM ran).
        if proposal is None:
            return RoutingDecision.hitl(
                ReasonCode.SCHEMA_INVALID, queue=ReviewQueue.LOW_CONFIDENCE.value
            )

        if isinstance(proposal.root, InsufficientContext):
            return RoutingDecision.hitl(
                ReasonCode.RETRIEVAL_FLOOR, queue=ReviewQueue.LOW_CONFIDENCE.value
            )

        # The ticket's category is Jev's, never the LLM's `proposed_category`
        # (ADR-0017). Only the branches that act on it check its confidence:
        # an auto-reply takes its KB page's category instead.
        category = self._confident_category(signals)

        # ── Clarify: ask which of the shown pages the requester means (ADR-0016) ──
        # Before trust on purpose: a question grants nothing and changes no
        # system, and the trust score prices the risk of an automatic action.
        if isinstance(proposal.root, ClarificationProposal):
            chosen_meta = categories.get(chosen)
            if chosen_meta is not None and chosen_meta.is_security:
                # Something may already be wrong. A human gets it now; it never
                # waits on a requester's answer. A rule, not a threshold: Jev's
                # confidence doesn't matter, a human gets it either way.
                return RoutingDecision.hitl(
                    ReasonCode.CLARIFY_SECURITY, queue=ReviewQueue.LOW_CONFIDENCE.value, priority=2
                )
            if category is None:
                return RoutingDecision.hitl(
                    ReasonCode.CATEGORY_LOW_CONFIDENCE, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if not signals.generation.clarify_options_in_topk:
                return RoutingDecision.hitl(
                    ReasonCode.CLARIFY_OPTIONS_NOT_SHOWN, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if signals.policy.clarifications_asked >= th.clarification.max_rounds:
                # One question per ticket, then a person (ADR-0023).
                return RoutingDecision.hitl(
                    ReasonCode.CLARIFY_ROUND_CAP, queue=ReviewQueue.CLARIFICATION.value
                )
            return RoutingDecision(
                branch=Branch.CLARIFY,
                reason_code=ReasonCode.ALL_CHECKS_PASSED,
                reason_detail="all clarify checks passed",
                category=category,
                queue=ReviewQueue.CLARIFICATION,
            )

        # ═══════════════ TRUST-BASED ROUTING ═══════════════
        trust = compute_trust(signals).value
        g = signals.generation

        # ── Branch A: auto-reply ──
        if isinstance(proposal.root, AutoReplyProposal):
            # Authority comes from KB METADATA, not from the LLM. The model
            # cannot grant itself permission to auto-reply (ADR-0002).
            if kb is None or not kb.auto_reply_allowed:
                return RoutingDecision.hitl(
                    ReasonCode.KB_NOT_AUTHORIZED, queue=ReviewQueue.LOW_CONFIDENCE.value
                )

            if not g.quote_source_in_topk:
                return RoutingDecision.hitl(
                    ReasonCode.QUOTE_SOURCE_MISMATCH, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if g.quote_match_ratio < th.quote_match:
                return RoutingDecision.hitl(
                    ReasonCode.QUOTE_INVALID, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if not g.negation_consistent:
                return RoutingDecision.hitl(
                    ReasonCode.NEGATION_MISMATCH, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if not g.cited_is_rerank_choice:
                return RoutingDecision.hitl(
                    ReasonCode.RERANK_DISAGREES, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if signals.retrieval.rerank_confidence < th.retrieval.min_rerank_confidence:
                return RoutingDecision.hitl(
                    ReasonCode.RERANK_LOW_CONFIDENCE, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if trust < th.t_auto:
                return RoutingDecision.hitl(
                    ReasonCode.TRUST_BELOW_AUTO, queue=ReviewQueue.LOW_CONFIDENCE.value
                )

            return RoutingDecision(
                branch=Branch.AUTO_REPLY,
                reason_code=ReasonCode.ALL_CHECKS_PASSED,
                reason_detail="all auto-reply checks passed",
                kb_slug=kb.slug,
                trust=trust,
            )

        # ── Runbook: ALWAYS through HITL, no exceptions (ADR-0006) ──
        if isinstance(proposal.root, RunbookProposal):
            # No trust comparison in this branch, ever. This is a write to a
            # real system; no threshold is high enough to skip a human here.
            return RoutingDecision.hitl(
                ReasonCode.ALL_CHECKS_PASSED,
                queue=ReviewQueue.RUNBOOK_APPROVAL.value,
                detail="runbook proposals always require human approval",
                draft_payload=proposal.root.draft_payload,
            )

        # ── Branch B: auto-route ──
        if isinstance(proposal.root, RouteProposal):
            if category is None:
                return RoutingDecision.hitl(
                    ReasonCode.CATEGORY_LOW_CONFIDENCE, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            route_meta = categories.get(category)
            if route_meta is None or not route_meta.is_routable:
                return RoutingDecision.hitl(
                    ReasonCode.CATEGORY_NOT_ROUTABLE, queue=ReviewQueue.LOW_CONFIDENCE.value
                )
            if trust < th.t_route:
                return RoutingDecision.hitl(
                    ReasonCode.TRUST_BELOW_ROUTE, queue=ReviewQueue.LOW_CONFIDENCE.value
                )

            return RoutingDecision(
                branch=Branch.AUTO_ROUTE,
                reason_code=ReasonCode.ALL_CHECKS_PASSED,
                reason_detail="all auto-route checks passed",
                category=category,
                trust=trust,
            )

        return RoutingDecision.hitl(
            ReasonCode.SCHEMA_INVALID, queue=ReviewQueue.LOW_CONFIDENCE.value
        )

    def hard_gate(self, signals: TrustSignals) -> RoutingDecision | None:
        """The decision of the first hard gate the signals' policy fails, in order, or None."""

        p = signals.policy

        if p.injection_detected:
            return RoutingDecision.block(ReasonCode.INJECTION_DETECTED, alert_security=True)

        if p.pii_level is PIILevel.CRITICAL:
            return RoutingDecision.block(ReasonCode.PII_CRITICAL, alert_security=True)

        if p.mass_incident:
            return RoutingDecision.escalate(ReasonCode.MASS_INCIDENT)

        if p.pii_level is PIILevel.MASK_FAILED:
            return RoutingDecision.hitl(
                ReasonCode.PII_MASK_FAILED, queue=ReviewQueue.MASK_FAILED.value, priority=1
            )

        if p.agent_handoff_reason is not None:
            return RoutingDecision.hitl(
                ReasonCode(p.agent_handoff_reason),
                queue=ReviewQueue.LOW_CONFIDENCE.value,
                priority=2,
            )

        return None

    def degraded(self, signals: TrustSignals, reason_code: ReasonCode) -> RoutingDecision:
        """The decision for a run that skipped ai-engine's proposal: the first hard gate the
        signals fail, else HITL for `reason_code`."""

        return self.hard_gate(signals) or RoutingDecision.hitl(
            reason_code,
            queue=ReviewQueue.LOW_CONFIDENCE.value,
            detail=f"degraded: {reason_code.value}",
            priority=2,
            gate_failed=reason_code.value,
        )

    def _confident_category(self, signals: TrustSignals) -> str | None:
        """Jev's category, when it chose one with at least
        `classification.min_confidence` (ADR-0017). The LLM's
        `proposed_category` is never a fallback: it is log-only, and a silent
        switch of classifier would route on a category nobody calibrated."""

        c = signals.classification
        if (
            c.category_choice is None
            or c.category_confidence < self.thresholds.classification.min_confidence
        ):
            return None
        return c.category_choice
