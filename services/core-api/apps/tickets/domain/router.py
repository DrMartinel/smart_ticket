"""
Switch Router — spec §8. The only module allowed to decide `Branch`
(ADR-0001). `Router` is pure: a frozen object built from the thresholds, with
no I/O, no side effects and no imported globals — `thresholds` and the
category set are always passed in, which is what makes 100% branch coverage possible with plain
unit tests.

Hard gates run in a specific order (spec §8, table §8.1) and that order is
load-bearing: mass_incident is checked BEFORE anything duplicate-related,
because 40 identical tickets in 10 minutes is an outage, not spam to
dedupe. Runbook proposals always resolve to HITL (ADR-0006). Doubts are labels: they are
recorded and never change the team (ADR-0066, ADR-0071).
"""

from __future__ import annotations


from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from apps.tickets.domain.patterns import PIILevel
from infrastructure.dtos import (
    CategoryOption,
    InsufficientContext,
    LLMProposalEnvelope,
    NoRunbookProposal,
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
    AUTO_ROUTE = "auto_route"
    HITL = "hitl"
    BLOCK = "block"
    ESCALATE = "escalate"


class ReasonCode(StrEnum):
    # hard gates
    INJECTION_DETECTED = "injection_detected"
    PII_CRITICAL = "pii_critical"
    PII_MASK_FAILED = "pii_mask_failed"
    SCHEMA_INVALID = "schema_invalid"
    MASS_INCIDENT = "mass_incident"
    RETRIEVAL_FLOOR = "retrieval_below_floor"
    # The proposal said the ticket lacks what is needed to act on it
    INSUFFICIENT_CONTEXT = "insufficient_context"
    # No longer produced: the trust score was removed (ADR-0071). Kept so decisions
    # persisted before that still deserialize.
    TRUST_BELOW_ROUTE = "trust_below_route_threshold"
    # Jev chose no category, or one it was unsure of (ADR-0017) — kept for historical deserialization
    CATEGORY_LOW_CONFIDENCE = "category_low_confidence"
    # The tag set has no tag, or no security tag, or Jev chose one outside it (ADR-0049)
    CATEGORY_SET_INVALID = "category_set_invalid"
    # Jev's category is one a manager hasn't made routable (ADR-0049) — kept for historical deserialization
    CATEGORY_NOT_ROUTABLE = "category_not_routable"
    # Multi-label tag scoring: no tag scored >= threshold (0.65)
    TAG_LOW_CONFIDENCE = "tag_low_confidence"
    # At least one matched tag is in shadow mode (is_routable=False)
    TAG_NOT_ROUTABLE = "tag_not_routable"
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
    # A live runbook plan acted and a person must look (ADR-0079); never chosen by the router
    RUNBOOK_GOAL_NOT_REACHED = "runbook_goal_not_reached"
    RUNBOOK_SEND_FAILED = "runbook_send_failed"
    RUNBOOK_OUTCOME_UNKNOWN = "runbook_outcome_unknown"
    PLAN_AMBIGUOUS = "plan_ambiguous"
    RUNBOOK_PLAN_PAUSED = "runbook_plan_paused"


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

AGENT_ROUTABLE_HANDOFFS = frozenset({ReasonCode.AGENT_NEEDS_STAFF, ReasonCode.AGENT_UNRESOLVED})
"""The hand-offs the person confirmed with nothing gone wrong, which are routed like any ticket
(ADR-0060)."""

AGENT_SECURITY_HANDOFFS = frozenset(
    {
        ReasonCode.AGENT_INJECTION_DETECTED,
        ReasonCode.AGENT_INJECTION_IN_RESULT,
        ReasonCode.AGENT_MASK_FAILED,
        ReasonCode.AGENT_PII_CRITICAL,
    }
)
"""The hand-offs security holds (ADR-0066)."""

INJECTION_REASONS = frozenset(
    {
        ReasonCode.INJECTION_DETECTED,
        ReasonCode.AGENT_INJECTION_DETECTED,
        ReasonCode.AGENT_INJECTION_IN_RESULT,
    }
)
"""The block reasons security reviews as an attack; the others are about personal data."""


class ReviewQueue(StrEnum):
    PII_VERIFY = "pii_verify"
    LOW_CONFIDENCE = "low_confidence"
    INJECTION = "injection"
    MASK_FAILED = "mask_failed"
    RUNBOOK_APPROVAL = "runbook_approval"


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
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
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
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> RoutingDecision:
        """Builds a HITL decision for `queue`."""
        resolved_tags = list(tags) if tags is not None else ([category] if category else [])
        primary = resolved_tags[0] if resolved_tags else category
        return cls(
            branch=Branch.HITL,
            reason_code=reason_code,
            reason_detail=detail or reason_code.value,
            gate_failed=gate_failed,
            queue=ReviewQueue(queue),
            priority=priority,
            draft_payload=draft_payload,
            category=primary,
            tags=resolved_tags,
        )

    @classmethod
    def auto_route(
        cls,
        reason_code: ReasonCode,
        category: str | None,
        *,
        detail: str = "",
        gate_failed: str | None = None,
        tags: list[str] | None = None,
    ) -> RoutingDecision:
        """Builds an AUTO_ROUTE decision to the team of `category` (`tags[0]`), or the fallback team."""
        resolved_tags = list(tags) if tags is not None else ([category] if category else [])
        primary = resolved_tags[0] if resolved_tags else category
        return cls(
            branch=Branch.AUTO_ROUTE,
            reason_code=reason_code,
            reason_detail=detail or reason_code.value,
            gate_failed=gate_failed,
            category=primary,
            tags=resolved_tags,
        )


@dataclass(frozen=True)
class Router:
    """Chooses the `Branch` for a ticket's signals and proposal, under `thresholds`."""

    thresholds: Thresholds

    def _raw_tag_slugs(self, signals: TrustSignals) -> list[str]:
        """All tag slugs reported in `signals.classification`, in descending score order."""
        c = signals.classification
        if c.tags:
            return [t.slug for t in c.tags]
        if c.category_choice is not None:
            return [c.category_choice]
        return []

    def matched_tags(self, signals: TrustSignals, categories: CategorySet) -> list[str]:
        """Matched active tag slugs (`score >= min_confidence`, max 3), with any security tag
        ordered first so security handling takes precedence."""
        if not categories.is_usable():
            return []
        min_conf = self.thresholds.classification.min_confidence
        c = signals.classification
        if c.tags:
            scored = sorted(
                (t for t in c.tags if t.score >= min_conf),
                key=lambda item: (-item.score, item.slug),
            )
            slugs = [t.slug for t in scored[:3]]
        elif c.category_choice is not None and c.category_confidence >= min_conf:
            slugs = [c.category_choice]
        else:
            slugs = []

        metas = [categories.get(s) for s in slugs]
        if any(m is None for m in metas):
            return []
        valid_metas = [m for m in metas if m is not None]
        # Security tag takes precedence as primary tag.
        security = [m.slug for m in valid_metas if m.is_security]
        non_security = [m.slug for m in valid_metas if not m.is_security]
        return [*security, *non_security][:3]

    def route(
        self,
        signals: TrustSignals,
        proposal: LLMProposalEnvelope | None,
        categories: CategorySet,
    ) -> RoutingDecision:
        """Chooses the branch for one ticket, against the active `categories` (ADR-0066)."""

        gated = self.hard_gate(signals)
        if gated is not None:
            return gated

        evidence = self.evidence_doubt(signals, categories)
        matched = self.matched_tags(signals, categories)
        category = self.team_category(signals, categories)

        # A proposal kind the router has no branch for reaches a person.
        if proposal is not None and not isinstance(
            proposal.root, (NoRunbookProposal, RunbookProposal, InsufficientContext)
        ):
            return RoutingDecision.hitl(
                ReasonCode.SCHEMA_INVALID,
                queue=ReviewQueue.LOW_CONFIDENCE.value,
                tags=matched,
            )

        # ── Auto-route ──
        # The ticket's tags are Jev's, never the LLM's (ADR-0017). A doubt is
        # recorded as the reason and never changes the team (ADR-0066). A runbook
        # proposal is advice for the resolver, never a gate (ADR-0072).
        doubt = evidence or self.proposal_doubt(signals, proposal, categories)
        if doubt is ReasonCode.TAG_NOT_ROUTABLE:
            return RoutingDecision.hitl(
                ReasonCode.TAG_NOT_ROUTABLE,
                queue=ReviewQueue.LOW_CONFIDENCE.value,
                category=matched[0] if matched else None,
                tags=matched,
            )
        if doubt is not None:
            return RoutingDecision.auto_route(doubt, category, tags=matched)
        return RoutingDecision.auto_route(
            ReasonCode.ALL_CHECKS_PASSED,
            category,
            detail="all auto-route checks passed",
            tags=matched,
        )

    def evidence_doubt(self, signals: TrustSignals, categories: CategorySet) -> ReasonCode | None:
        """The first doubt about what a ticket's run had to go on, or None."""

        handoff = signals.policy.agent_handoff_reason
        if handoff is not None and ReasonCode(handoff) not in AGENT_ROUTABLE_HANDOFFS:
            return ReasonCode(handoff)

        # A set with no security tag or a blank description, or Jev's choice outside it (ADR-0049).
        raw_slugs = self._raw_tag_slugs(signals)
        if not categories.is_usable() or any(categories.get(s) is None for s in raw_slugs):
            return ReasonCode.CATEGORY_SET_INVALID

        # Before the schema check: a run refused before the LLM has no proposal, and its reason is
        # the floor. The floor is on Jev's passages' total (ADR-0026).
        if (
            signals.retrieval.rerank_total < self.thresholds.retrieval_floor
            or signals.retrieval.rerank_chose_none
        ):
            return ReasonCode.RETRIEVAL_FLOOR
        return None

    def proposal_doubt(
        self,
        signals: TrustSignals,
        proposal: LLMProposalEnvelope | None,
        categories: CategorySet,
    ) -> ReasonCode | None:
        """The first doubt about a ticket's proposal or tags, or None."""

        # No proposal: the LLM's reply did not parse into one.
        if proposal is None:
            return ReasonCode.SCHEMA_INVALID
        if isinstance(proposal.root, InsufficientContext):
            return ReasonCode.INSUFFICIENT_CONTEXT
        matched = self.matched_tags(signals, categories)
        if not matched:
            return ReasonCode.TAG_LOW_CONFIDENCE
        metas = [categories.get(slug) for slug in matched]
        if any(m is not None and not m.is_routable for m in metas):
            return ReasonCode.TAG_NOT_ROUTABLE
        return None

    def team_category(self, signals: TrustSignals, categories: CategorySet) -> str | None:
        """Primary tag when all matched tags are routable and usable, else None for the
        fallback team (ADR-0066)."""
        matched = self.matched_tags(signals, categories)
        if not matched:
            return None
        metas = [categories.get(slug) for slug in matched]
        if any(m is None or not m.is_routable for m in metas):
            return None
        return matched[0]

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
            return RoutingDecision.block(ReasonCode.PII_MASK_FAILED, alert_security=True)

        if (
            p.agent_handoff_reason is not None
            and ReasonCode(p.agent_handoff_reason) in AGENT_SECURITY_HANDOFFS
        ):
            return RoutingDecision.block(ReasonCode(p.agent_handoff_reason), alert_security=True)

        return None

    def degraded(
        self, signals: TrustSignals, reason_code: ReasonCode, categories: CategorySet
    ) -> RoutingDecision:
        """The decision for a run that skipped ai-engine's proposal: the first hard gate the
        signals fail, else a route to the team of any category Jev chose, or the fallback team,
        for the agent's hand-off failure or `reason_code`."""

        gated = self.hard_gate(signals)
        if gated is not None:
            return gated
        handoff = signals.policy.agent_handoff_reason
        if handoff is not None and ReasonCode(handoff) not in AGENT_ROUTABLE_HANDOFFS:
            reason = ReasonCode(handoff)
        else:
            reason = reason_code
        return RoutingDecision.auto_route(
            reason,
            self.team_category(signals, categories),
            detail=f"degraded: {reason_code.value}",
            gate_failed=reason_code.value,
            tags=self.matched_tags(signals, categories),
        )
