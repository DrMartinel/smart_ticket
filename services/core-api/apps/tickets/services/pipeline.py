"""
The per-ticket pipeline that runs after submission has masked the ticket:
embed/incident-check → ai-engine → trust score → route →
execute-or-enqueue-HITL. This is the one place all the pieces from §5–§9
come together per ticket. `tasks.process_ticket` is its Celery entry point.

Every failure here ends in a RoutingDecision and a team or a ReviewItem — never an
exception out of the task. A ticket that raises is left at status="new",
invisible to every queue (spec §10.3).

Each run is recorded as an `AiRun` keyed `{ticket_id}:{attempt}`. With
`acks_late=True` (settings), a redelivered message collides on that key in
`_persist_ai_run` and reuses the existing row rather than creating a second
side effect — so a worker dying mid-task cannot route a ticket twice.
"""

from __future__ import annotations

import logging
from typing import cast

import httpx
from django.conf import settings
from django.db import IntegrityError, transaction
from pydantic import ValidationError

from infrastructure.dtos import (
    AgentHandoffReason,
    AIRunResponse,
    EngineSignals,
    LLMProposalEnvelope,
    ClassificationSignals,
    PolicySignals,
    RetrievalSignals,
    RunbookOption,
    TicketMasked,
    TrustSignals,
)
from infrastructure.ai_engine import AIEngineUnavailable, ai_engine
from apps.teams.services.assignment import assignment
from apps.teams.domain.vocabulary import AssignmentTrigger
from apps.tickets.domain.router import (
    INJECTION_REASONS,
    Branch,
    CategoryMeta,
    CategorySet,
    ReasonCode,
    ReviewQueue,
    Router,
    RoutingDecision as Decision,
)
from apps.tickets.domain.patterns import PIILevel

from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.chat.services.conversations import conversations
from apps.incidents.services.incidents import incidents
from apps.infra.services.customers import customers
from apps.itsm_mock.models import ExecutorKind, Runbook
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.review.models import ReviewItem
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.security.services.alerts import security_alerts
from apps.security.domain.vocabulary import AlertKind
from apps.tickets.models import AiRun, RoutingDecision, Ticket

logger = logging.getLogger(__name__)

type TaskResult = dict[str, str]

# The degraded reasons of runs that skipped the router's proposal checks.
_DEGRADED = frozenset(
    {
        ReasonCode.EMBEDDING_UNAVAILABLE.value,
        ReasonCode.BUDGET_EXCEEDED.value,
        ReasonCode.AI_ENGINE_UNAVAILABLE.value,
        ReasonCode.ALL_LLM_DOWN.value,
    }
)


def trust_signals(
    engine: EngineSignals,
    pii_level: PIILevel,
    *,
    agent_handoff_reason: AgentHandoffReason | None,
) -> TrustSignals:
    """ai-engine's findings plus the policy core-api knows itself: the ticket's PII level and why
    the agent handed it off (F15). Pure."""
    return TrustSignals(
        retrieval=engine.retrieval,
        classification=engine.classification,
        policy=PolicySignals(
            pii_level=pii_level,
            injection_detected=engine.injection_detected,
            mass_incident=False,
            agent_handoff_reason=agent_handoff_reason,
        ),
    )


def category_set() -> CategorySet:
    """The active categories as triage reads them, in slug order (ADR-0049)."""
    return CategorySet(
        categories=tuple(
            CategoryMeta(
                slug=c.slug,
                description=c.description,
                is_security=c.is_security,
                is_routable=c.is_routable,
                version=c.version,
            )
            for c in Category.objects.for_triage()
        )
    )


def runnable_runbooks() -> list[RunbookOption]:
    """The active, approved catalog runbooks the triage LLM may propose (F12); a cloud runbook
    only a plan runs is never one."""
    rows = (
        Runbook.objects.filter(is_active=True, approved_at__isnull=False)
        .exclude(executor=ExecutorKind.INFRA.value)
        .order_by("code")
    )
    out: list[RunbookOption] = []
    for r in rows:
        cfg = r.config if isinstance(r.config, dict) else {}
        groups = cfg.get("allowed_groups")
        out.append(
            RunbookOption(
                code=r.code,
                title=r.title,
                required_fields=list(r.required_fields or []),
                target_rule=r.target_rule,
                risk=r.risk,
                allowed_groups=[str(g) for g in groups] if isinstance(groups, list) else [],
            )
        )
    return out


def _degraded_signals(ticket: Ticket) -> TrustSignals:
    """The signals of a run ai-engine never scored: nothing found, under the ticket's own policy."""
    nothing_found = EngineSignals(
        retrieval=RetrievalSignals(rerank_top1=0.0, rerank_margin=0.0, docs_above_floor=0),
        classification=ClassificationSignals(category_choice=None, category_confidence=0.0),
        injection_detected=False,
    )
    return trust_signals(
        nothing_found,
        PIILevel(ticket.pii_level),
        agent_handoff_reason=cast("AgentHandoffReason | None", ticket.agent_handoff_reason),
    )


def _persist_ai_run(
    ticket: Ticket,
    idempotency_key: str,
    signals: TrustSignals,
    proposal: LLMProposalEnvelope | None,
    *,
    resp: AIRunResponse | None = None,
    degraded_reason: str | None = None,
) -> AiRun:
    try:
        with transaction.atomic():
            return AiRun.objects.create(
                ticket=ticket,
                idempotency_key=idempotency_key,
                prompt_version=resp.prompt_version if resp else "n/a",
                model=resp.model if resp else "n/a",
                graph_version=resp.graph_version if resp else "n/a",
                proposed_draft=proposal.model_dump(mode="json") if proposal else None,
                trust_signals=signals.model_dump(mode="json"),
                retrieved_chunks=resp.retrieved_chunks if resp else [],
                tokens_in=resp.tokens_in if resp else None,
                tokens_out=resp.tokens_out if resp else None,
                cost_usd=resp.cost_usd if resp else 0,
                latency_ms=resp.latency_ms if resp else None,
                degraded_reason=degraded_reason,
            )
    except IntegrityError:
        # Idempotency key collision: this exact attempt was already
        # recorded by another delivery of the same message (spec §10.3,
        # acks_late redelivery). Return the existing row instead of
        # creating a duplicate side effect.
        return AiRun.objects.get(idempotency_key=idempotency_key)


def _finalize(
    ticket: Ticket,
    ai_run: AiRun,
    decision: Decision,
    trace_id: str,
    categories: CategorySet,
) -> TaskResult:
    snapshot = rollout.snapshot()

    with transaction.atomic():
        recorded = RoutingDecision.objects.create(
            ticket=ticket,
            ai_run=ai_run,
            branch=decision.branch.value,
            reason_code=decision.reason_code.value,
            reason_detail=decision.reason_detail,
            gate_failed=decision.gate_failed,
            thresholds_used=router.thresholds.model_dump(mode="json"),
            categories_used=categories.as_used(),
            rollout_snapshot=snapshot,
        )
        held_back = recorded.was_held_back()

        AuditLog.objects.record(
            "routing_decided",
            actor_type="system",
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "branch": decision.branch.value,
                "reason_code": decision.reason_code.value,
                "thresholds_version": router.thresholds.version,
            },
            trace_id=trace_id,
        )

        conversations.after_decision(ticket, decision.branch)

        if decision.alert_security:
            security_alerts.raise_(
                AlertKind(decision.reason_code.value),
                ticket=ticket,
                subject_user=ticket.reporter,
                payload={
                    "reason_code": decision.reason_code.value,
                    "ticket_public_id": ticket.public_id,
                },
                detail=f"{ticket.public_id}: {decision.reason_code.value}",
                trace_id=trace_id,
            )

        _execute_or_enqueue(ticket, ai_run, decision, held_back)

    return {"ticket_public_id": ticket.public_id, "branch": decision.branch.value}


def _tag_scores_from_run(ai_run: AiRun | None) -> dict[str, float]:
    if ai_run is None:
        return {}
    cls_sig = (ai_run.trust_signals or {}).get("classification") or {}
    out: dict[str, float] = {}
    for entry in cls_sig.get("tags") or []:
        if isinstance(entry, dict) and entry.get("slug"):
            out[str(entry["slug"])] = float(entry.get("score") or 0.0)
    if not out and cls_sig.get("category_choice"):
        out[str(cls_sig["category_choice"])] = float(cls_sig.get("category_confidence") or 0.0)
    return out


def _apply_decision_tags(ticket: Ticket, decision: Decision, ai_run: AiRun | None) -> None:
    slugs = (
        list(decision.tags) if decision.tags else ([decision.category] if decision.category else [])
    )
    if not slugs:
        return
    scores = _tag_scores_from_run(ai_run)
    ticket.set_tags([(s, scores.get(s)) for s in slugs], source="ai")


def _execute_or_enqueue(
    ticket: Ticket,
    ai_run: AiRun | None,
    decision: Decision,
    held_back: bool,
) -> None:
    branch = decision.branch

    if branch is Branch.BLOCK:
        lifecycle.system_move(ticket, PipelineStatus.BLOCKED)
        lifecycle.enter_handoff_workflow(ticket, ticket.primary_tag, actor=None)
        queue = (
            ReviewQueue.INJECTION
            if decision.reason_code in INJECTION_REASONS
            else ReviewQueue.PII_VERIFY
        )
        ReviewItem.objects.create(ticket=ticket, ai_run=ai_run, queue=queue.value, priority=1)
        assignment.give_team(ticket, AssignmentTrigger.TRIAGE)
        return

    if branch is Branch.ESCALATE:
        lifecycle.system_move(ticket, PipelineStatus.ESCALATED)
        lifecycle.enter_handoff_workflow(ticket, ticket.primary_tag, actor=None)
        assignment.give_team(ticket, AssignmentTrigger.TRIAGE)
        if decision.reason_code is ReasonCode.MASS_INCIDENT and incidents.attach(ticket):
            return
        ReviewItem.objects.create(
            ticket=ticket, ai_run=ai_run, queue=ReviewQueue.LOW_CONFIDENCE.value, priority=1
        )
        return

    if branch is Branch.HITL:
        _apply_decision_tags(ticket, decision, ai_run)
        lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)
        ReviewItem.objects.create(
            ticket=ticket,
            ai_run=ai_run,
            queue=(decision.queue.value if decision.queue else ReviewQueue.LOW_CONFIDENCE.value),
            priority=decision.priority,
        )
        assignment.give_team(ticket, AssignmentTrigger.TRIAGE)
        return

    # branch is AUTO_ROUTE
    if held_back:
        lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)
        ReviewItem.objects.create(
            ticket=ticket, ai_run=ai_run, queue=ReviewQueue.LOW_CONFIDENCE.value, priority=3
        )
        assignment.give_team(ticket, AssignmentTrigger.TRIAGE)
        return

    _apply_decision_tags(ticket, decision, ai_run)
    lifecycle.system_move(ticket, PipelineStatus.AUTO_ROUTED)
    lifecycle.enter_handoff_workflow(ticket, ticket.primary_tag, actor=None)
    assignment.assign_after_handoff(
        ticket, AssignmentTrigger.AUTO_ROUTE, category=ticket.primary_tag
    )


def ticket_process(ticket_id: str) -> TaskResult:
    """Runs one ticket from embedding to a recorded routing decision.

    Each call is a new attempt: it creates a new `AiRun` and `RoutingDecision`.
    Does not raise for an embedding, ai-engine, LLM or budget failure; those
    reach a human with their own `ReasonCode`.
    """
    ticket = Ticket.objects.select_related("reporter", "conversation").get(id=ticket_id)
    trace_id = f"ticket-{ticket.public_id}"
    customers.stamp(ticket)

    attempt = AiRun.objects.filter(ticket=ticket).count() + 1
    idempotency_key = f"{ticket.id}:{attempt}"
    categories = category_set()

    # ── Embedding + incident detection (core-api owns this, spec §1 map) ──
    combined_text = f"{ticket.subject_masked}\n{ticket.body_masked}"
    try:
        embedding = ai_engine.embed(combined_text)
        ticket.store_embedding(embedding.vector, embedding.model)
        verdict = incidents.classify(ticket, embedding.vector)
    except (httpx.HTTPError, ValueError) as e:
        # Same fail-open-to-human principle as the AIEngineUnavailable
        # branch below (spec §10.3: "khi degrade, luôn đẩy về con người").
        # Without this, an embedding outage left the ticket stuck
        # at status="new" forever — no RoutingDecision, no ReviewItem,
        # invisible to every queue and dashboard.
        logger.warning(
            "embedding unavailable for ticket %s: %s — failing open to a person",
            ticket.public_id,
            e,
        )
        signals = _degraded_signals(ticket)
        decision = router.degraded(signals, ReasonCode.EMBEDDING_UNAVAILABLE, categories)
        ai_run = _persist_ai_run(
            ticket, idempotency_key, signals, None, degraded_reason="embedding_unavailable"
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    if verdict.kind == "duplicate" and verdict.of:
        original = Ticket.objects.filter(id=verdict.of).first()
        if original:
            ticket.duplicate_of = original
            ticket.save(update_fields=["duplicate_of"])
            if not ticket.tag_slugs and original.tag_slugs:
                ticket.set_tags(original.tag_slugs, source="duplicate")

    if verdict.kind == "mass_incident":
        # Skip the AI engine entirely: a mass incident goes to a person (spec §9).
        signals = _degraded_signals(ticket)
        signals.policy.mass_incident = True
        decision = router.route(signals, None, categories)
        ai_run = _persist_ai_run(
            ticket, idempotency_key, signals, None, degraded_reason="mass_incident_short_circuit"
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    # ── Budget: daily cost ceiling (core-api owns this — it's the only
    # side with write access to ai_runs, so it's the only side that can
    # actually see total daily spend) ──
    ceiling = settings.THRESHOLDS.budget.daily_cost_ceiling_usd
    if AiRun.objects.cost_today_usd() >= ceiling:
        signals = _degraded_signals(ticket)
        decision = router.degraded(signals, ReasonCode.BUDGET_EXCEEDED, categories)
        ai_run = _persist_ai_run(
            ticket, idempotency_key, signals, None, degraded_reason="budget_exceeded"
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    # No category set Jev can choose from (ADR-0049): the router's earlier gates still decide.
    if not categories.is_usable():
        signals = _degraded_signals(ticket)
        decision = router.route(signals, None, categories)
        ai_run = _persist_ai_run(
            ticket, idempotency_key, signals, None, degraded_reason="category_set_invalid"
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    # ── Call ai-engine ──
    masked = TicketMasked(
        ticket_public_id=ticket.public_id,
        subject_masked=ticket.subject_masked,
        body_masked=ticket.body_masked,
        pii_level=PIILevel(ticket.pii_level),
        placeholder_keys=list(ticket.pii_map.keys()),
        prior_turns=conversations.context_for(ticket) if ticket.conversation_id else [],
    )

    try:
        resp = ai_engine.analyze(
            masked,
            request_id=idempotency_key,
            categories=categories.options(),
            runbooks=runnable_runbooks(),
        )
    except AIEngineUnavailable as e:
        logger.warning(
            "ai-engine unavailable for ticket %s: %s — failing open to a person",
            ticket.public_id,
            e,
        )
        signals = _degraded_signals(ticket)
        decision = router.degraded(signals, ReasonCode.AI_ENGINE_UNAVAILABLE, categories)
        ai_run = _persist_ai_run(
            ticket, idempotency_key, signals, None, degraded_reason="ai_engine_unavailable"
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    # The chat LLM failed. Routed here rather than through the router, which
    # sees only proposal=None and would label an outage SCHEMA_INVALID — the
    # same code as "the model returned bad JSON".
    if resp.degraded_reason == ReasonCode.ALL_LLM_DOWN.value:
        signals = trust_signals(
            resp.signals,
            masked.pii_level,
            agent_handoff_reason=cast("AgentHandoffReason | None", ticket.agent_handoff_reason),
        )
        decision = router.degraded(signals, ReasonCode.ALL_LLM_DOWN, categories)
        ai_run = _persist_ai_run(
            ticket,
            idempotency_key,
            signals,
            resp.proposal,
            resp=resp,
            degraded_reason=resp.degraded_reason,
        )
        return _finalize(ticket, ai_run, decision, trace_id, categories)

    signals = trust_signals(
        resp.signals,
        masked.pii_level,
        agent_handoff_reason=cast("AgentHandoffReason | None", ticket.agent_handoff_reason),
    )
    decision = router.route(signals, resp.proposal, categories)
    ai_run = _persist_ai_run(
        ticket,
        idempotency_key,
        signals,
        resp.proposal,
        resp=resp,
        degraded_reason=resp.degraded_reason,
    )
    return _finalize(ticket, ai_run, decision, trace_id, categories)


def route_waiting(*, dry_run: bool) -> list[tuple[str, str]]:
    """Routes the tickets that wait, unowned, in the `low_confidence` review from their stored
    signals (ADR-0066), and returns each one's id and what happened; changes nothing on a dry
    run."""
    if not rollout.is_live(FlagBranch.AUTO_ROUTE):
        return []
    categories = category_set()
    done: list[tuple[str, str]] = []
    for item in ReviewItem.objects.waiting_to_route():
        with transaction.atomic():
            ticket = Ticket.objects.select_for_update().get(pk=item.ticket_id)
            # The item may have been claimed or decided since it was listed.
            fresh = ReviewItem.objects.waiting_to_route().filter(pk=item.pk).first()
            if fresh is None or fresh.ai_run is None:
                done.append((ticket.public_id, "skipped: no longer waiting"))
                continue
            run = fresh.ai_run
            try:
                signals = TrustSignals.model_validate(run.trust_signals)
                proposal = (
                    LLMProposalEnvelope.model_validate(run.proposed_draft)
                    if run.proposed_draft
                    else None
                )
            except ValidationError:
                done.append((ticket.public_id, "skipped: its stored signals are of an older shape"))
                continue
            if run.degraded_reason in _DEGRADED:
                decision = router.degraded(signals, ReasonCode(run.degraded_reason), categories)
            else:
                decision = router.route(signals, proposal, categories)
            if decision.branch is not Branch.AUTO_ROUTE:
                done.append((ticket.public_id, f"skipped: {decision.branch.value}"))
                continue
            done.append((ticket.public_id, decision.category or "fallback team"))
            if dry_run:
                continue
            fresh.state = "resolved"
            fresh.save(update_fields=["state"])
            _finalize(ticket, run, decision, f"ticket-{ticket.public_id}", categories)
    return done


# --- the router, built from the thresholds loaded at startup ---

router = Router(settings.THRESHOLDS)
