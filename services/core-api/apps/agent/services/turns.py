"""An agent conversation's turns: taking a message, running it through ai-engine, recording what
the agent did, and handing a stopped turn to a person (F15, ADR-0046)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, Max, OuterRef, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from pydantic import SecretStr, ValidationError

from apps.accounts.domain.access import Access
from apps.accounts.models import User
from apps.accounts.permissions import Caller
from apps.accounts.services.sessions import SessionRefused, sessions
from apps.accounts.domain.catalog import Permission
from apps.agent.models import (
    TICKET_AT_ONCE,
    AgentAction,
    AgentActionState,
    AgentConversation,
    AgentConversationEnd,
    AgentConversationState,
    AgentStep,
    AgentSurface,
    AgentTurn,
    AgentTurnState,
)
from apps.agent.services.actions import AgentOrigin, agent_actions, sync_pending_actions
from apps.agent.services.steps import agent_steps
from apps.agent.domain.vocabulary import (
    HANDOFF_TEXT,
    ON_PURPOSE,
    STOP_REASONS,
    AgentError,
    AgentRefusal,
)
from apps.audit.models import AuditLog
from apps.chat.services.conversations import conversations
from apps.infra.domain.catalog import Catalog, Surface
from apps.rollout.services.rollout import rollout
from apps.rollout.domain.vocabulary import FlagBranch
from apps.security.services.alerts import security_alerts
from apps.security.domain.vocabulary import AlertKind
from apps.tickets.models import PiiQuarantine, Ticket
from apps.tickets.utils.crypto import build_quarantine_entries
from apps.tickets.services.intake import ticket_intake
from apps.tickets.domain.masking import mask_reply
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.router import ReasonCode
from infrastructure.ai_engine import AIEngineUnavailable, ai_engine
from apps.agent.request_schema import AgentPageContextIn
from apps.tickets.request_schema import TicketIn
from infrastructure.dtos import (
    AgentCatalog,
    AgentChoice,
    AgentEarlierTurn,
    AgentHandoffReason,
    AgentLimits,
    AgentPageContext,
    AgentTurnRequest,
    AgentTurnResponse,
    TicketDraftRequest,
)

logger = logging.getLogger(__name__)

_FLAGS = {AgentSurface.CHAT: FlagBranch.AGENT_CHAT, AgentSurface.CONSOLE: FlagBranch.AGENT_CONSOLE}
# The catalog each surface's turn carries, and the permission its catalog route needs.
_CATALOGS = {
    AgentSurface.CHAT: (Surface.CUSTOMER, Permission.INFRA_READ_OWN),
    AgentSurface.CONSOLE: (Surface.STAFF, Permission.INFRA_READ),
}
# What a write step's outcome shows the person (BR-F15-12); a read shows no receipt.
_RECEIPTS = {
    "ok": "done",
    "confirmation_required": "awaiting_confirmation",
    "drafted": "draft_waiting",
    "refused": "refused",
    "failed": "failed",
    "unknown": "unknown",
}
# A message at these levels goes to no model (BR-F15-08).
_UNREAD = {
    PIILevel.MASK_FAILED: ReasonCode.AGENT_MASK_FAILED,
    PIILevel.CRITICAL: ReasonCode.AGENT_PII_CRITICAL,
}
# Reasons that end the conversation with the turn.
_ENDS_CONVERSATION = {
    ReasonCode.AGENT_INJECTION_DETECTED: AgentConversationEnd.INJECTION,
    ReasonCode.AGENT_MASK_FAILED: AgentConversationEnd.MASK_FAILED,
}


@dataclass(frozen=True)
class SweepResult:
    actions_expired: int
    actions_superseded: int
    conversations_ended: int
    turns_failed: int


class AgentTurns:
    """Takes a person's message to the agent, runs it, and records or hands off what came back."""

    # ── a new message (FR-F15-001) ──

    def start(
        self,
        caller: Caller,
        message: str,
        surface: AgentSurface,
        conversation_id: uuid.UUID | None,
        page_context: AgentPageContextIn | None = None,
    ) -> AgentTurn:
        """Masks `message`, stores it as the conversation's next turn and queues the turn; a
        message whose masking failed or that holds critical PII hands off at once (BR-F15-08)."""
        if not rollout.is_live(_FLAGS[surface]):
            raise AgentError(403, AgentRefusal.AGENT_OFF, "the assistant is off")
        if surface is AgentSurface.CONSOLE:
            caller.require(Permission.TICKETS_READ)
        user = caller.user
        if caller.session_family is None:
            raise AgentError(403, AgentRefusal.AGENT_OFF, "this sign-in cannot run the assistant")
        taken: list[str] = []
        if conversation_id is not None:
            self._open_conversation(user, surface, conversation_id, lock=False)
            taken = list(AgentTurn.objects.pii_map_of(conversation_id))
        masked = async_to_sync(mask_reply)(
            message, settings.THRESHOLDS.masking.ner_max_share, taken=taken
        )
        sanitized_context = self._sanitize_page_context(page_context, surface, taken)
        entries = build_quarantine_entries(masked.placeholder_map)
        now = timezone.now()
        with transaction.atomic():
            if conversation_id is None:
                conversation = AgentConversation.objects.create(user=user, surface=surface.value)
            else:
                conversation = self._open_conversation(user, surface, conversation_id, lock=True)
            if conversation.turns.unfinished().exists():
                raise AgentError(
                    409, AgentRefusal.TURN_RUNNING, "the assistant is still working on a message"
                )
            last = conversation.turns.aggregate(last=Max("seq"))["last"] or 0
            turn = AgentTurn.objects.create(
                conversation=conversation,
                seq=last + 1,
                message_masked=masked.text_masked,
                pii_level=masked.pii_level.value,
                pii_map={ph: str(entry.ref) for ph, entry in entries.items()},
                page_context=sanitized_context,
                session_family=caller.session_family,
            )
            PiiQuarantine.objects.store_for_turn(turn, entries)
            conversation.last_activity_at = now
            conversation.save(update_fields=["last_activity_at"])
            reason = _UNREAD.get(masked.pii_level)
            if reason is None:
                # Imported here: tasks imports this module.
                from apps.agent import tasks

                transaction.on_commit(lambda: tasks.run_turn.delay(str(turn.id)))
                return turn
            AgentTurn.objects.filter(id=turn.id).update(
                state=AgentTurnState.RUNNING.value, started_at=now
            )
        self._hand_off(turn.id, reason)
        turn.refresh_from_db()
        return turn

    def _open_conversation(
        self, user: User, surface: AgentSurface, conversation_id: uuid.UUID, *, lock: bool
    ) -> AgentConversation:
        """The user's active conversation on `surface`; one idle too long is ended first."""
        rows = AgentConversation.objects.of_user(user).filter(
            id=conversation_id, surface=surface.value
        )
        conversation = (rows.select_for_update() if lock else rows).first()
        if conversation is None:
            raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such conversation")
        idle = timedelta(minutes=settings.THRESHOLDS.agent.conversation_idle_minutes)
        if conversation.is_active() and conversation.last_activity_at <= timezone.now() - idle:
            self.end(conversation, AgentConversationEnd.IDLE)
        if not conversation.is_active():
            raise AgentError(
                409, AgentRefusal.CONVERSATION_ENDED, "the conversation has ended; start a new one"
            )
        return conversation

    @staticmethod
    def _sanitize_page_context(
        page_context: AgentPageContextIn | None,
        surface: AgentSurface,
        taken: list[str],
    ) -> dict[str, Any] | None:
        """Accepts console page context only, masking any summary values as defense-in-depth."""
        if surface is not AgentSurface.CONSOLE or page_context is None:
            return None
        data = page_context.model_dump(mode="json")
        raw_summary = data.get("summary") or {}
        if raw_summary:
            clean_summary: dict[str, str] = {}
            for key, value in raw_summary.items():
                if not value:
                    continue
                masked = async_to_sync(mask_reply)(
                    value, settings.THRESHOLDS.masking.ner_max_share, taken=taken
                )
                if masked.pii_level in _UNREAD:
                    continue
                clean_summary[key] = masked.text_masked
            data["summary"] = clean_summary
        return data

    # ── running a turn (agent.run_turn) ──

    def run(self, turn_id: uuid.UUID) -> None:
        """Runs a queued turn once: mints its token, asks ai-engine, and records the result."""
        now = timezone.now()
        if not AgentTurn.objects.filter(id=turn_id, state=AgentTurnState.QUEUED.value).update(
            state=AgentTurnState.RUNNING.value, started_at=now
        ):
            return
        turn = AgentTurn.objects.select_related("conversation__user").get(id=turn_id)
        conversation = turn.conversation
        user = conversation.user
        if not rollout.is_live(_FLAGS[AgentSurface(conversation.surface)]):
            self._hand_off(turn.id, ReasonCode.AGENT_OFF)
            return
        if not conversation.is_active():
            self._hand_off(turn.id, ReasonCode.AGENT_CONVERSATION_ENDED)
            return
        try:
            token = sessions.issue_for_agent(
                user, turn.session_family, conversation=conversation.id, turn=turn.id
            )
        except SessionRefused:
            self._hand_off(turn.id, ReasonCode.AGENT_TOKEN_REFUSED)
            return
        chat_conversation = None
        if conversation.surface == AgentSurface.CHAT.value:
            chat_conversation = conversations.current(user)
            if chat_conversation is not None:
                conversation.chat_conversation = chat_conversation
                conversation.save(update_fields=["chat_conversation"])
        th = settings.THRESHOLDS.agent
        console = conversation.surface == AgentSurface.CONSOLE.value
        request = AgentTurnRequest(
            turn_id=turn.id,
            surface=cast(Any, conversation.surface),
            language=turn.language().value,
            message_masked=turn.message_masked,
            earlier_turns=self.earlier_turns(turn),
            limits=AgentLimits(
                max_steps=th.console_max_steps if console else th.max_steps,
                max_tool_calls=th.max_tool_calls_per_turn,
                max_read_calls=th.max_read_calls_per_turn,
                max_model_tokens=(
                    th.console_max_model_tokens_per_turn
                    if console
                    else th.max_model_tokens_per_turn
                ),
                max_choices=th.max_choices,
                max_handoff_summary_chars=th.max_handoff_summary_chars,
                min_decision_confidence=th.min_decision_confidence,
                min_choice_confidence=th.min_choice_confidence,
                max_guard_refusals=th.max_guard_refusals,
                max_actions=th.max_actions_per_turn,
                max_seconds=settings.AI_ENGINE_AGENT_READ_TIMEOUT_SEC,
            ),
            chat_conversation_id=chat_conversation.id if chat_conversation else None,
            actor_id=user.id,
            actor_username=user.username,
            token=SecretStr(token),
            catalog=self.catalog(user, AgentSurface(conversation.surface)),
            page_context=(
                AgentPageContext.model_validate(turn.page_context)
                if console and turn.page_context
                else None
            ),
        )
        try:
            response = ai_engine.agent_turn(request)
        except AIEngineUnavailable:
            self._hand_off(turn.id, ReasonCode.AGENT_ENGINE_UNAVAILABLE)
            return
        self._record(turn, response)

    @staticmethod
    def catalog(user: User, surface: AgentSurface) -> AgentCatalog | None:
        """The surface's query catalog, for a person who may read it (ADR-0052 decision 10)."""
        side, permission = _CATALOGS[surface]
        if not Access.of(user).holds(permission):
            return None
        listing = Catalog(side).listing(settings.THRESHOLDS.infra)
        return AgentCatalog.model_validate(asdict(listing))

    def earlier_turns(self, turn: AgentTurn) -> list[AgentEarlierTurn]:
        """The finished turns before `turn` that it carries, oldest first (BR-F15-17); a turn
        that read text the injection screen flagged carries no reply of its own."""
        earlier = (
            AgentTurn.objects.filter(conversation_id=turn.conversation_id, seq__lt=turn.seq)
            .exclude(state__in=(AgentTurnState.QUEUED.value, AgentTurnState.RUNNING.value))
            .exclude(pii_level__in=[level.value for level in _UNREAD])
            .annotate(
                read_flagged=Exists(
                    AgentStep.objects.filter(turn=OuterRef("pk"), injection_flagged=True)
                )
            )
            .order_by("-seq")[: settings.THRESHOLDS.agent.max_earlier_turns]
        )
        return [
            AgentEarlierTurn(
                message_masked=t.message_masked,
                reply="\n".join(
                    ([] if t.read_flagged else [t.reply_text])
                    + [f"[{r['outcome']}] {r['method']} {r['path']}" for r in t.receipts]
                ),
                choices=[AgentChoice.model_validate(c) for c in t.offered()],
            )
            for t in reversed(earlier)
        ]

    def _record(self, turn: AgentTurn, response: AgentTurnResponse) -> None:
        """Stores the turn's steps and outcome; a turn no longer running keeps what it has."""
        actions = set(
            AgentAction.objects.filter(
                turn=turn, id__in=[s.action_id for s in response.steps if s.action_id]
            ).values_list("id", flat=True)
        )
        with transaction.atomic():
            locked = AgentTurn.objects.select_for_update().get(id=turn.id)
            if locked.state != AgentTurnState.RUNNING.value:
                return
            agent_steps.complete(locked, response.steps, actions)
            locked.receipts = [
                {
                    "tool": step.tool,
                    "outcome": _RECEIPTS[step.outcome],
                    "method": step.method,
                    "path": step.path,
                    "action_id": str(step.action_id) if step.action_id in actions else None,
                }
                for step in response.steps
                if not step.read
            ]
            locked.tool_calls = len(response.steps)
            locked.model = response.model[:100]
            locked.prompt_version = response.prompt_version[:50]
            locked.tokens_in = response.tokens_in
            locked.tokens_out = response.tokens_out
            locked.cost_usd = response.cost_usd
            locked.decisions = [d.model_dump() for d in response.decisions]
            locked.guard_refusals = [r.model_dump() for r in response.guard_refusals]
            locked.rejection = response.rejection or ""
            if response.outcome != "handed_off":
                locked.state = response.outcome
                locked.stop_reason = (
                    STOP_REASONS[response.stop_reason].value
                    if response.stop_reason is not None
                    else None
                )
                locked.reply_text = response.reply
                locked.choices = locked.card_of(response.choices)
                locked.finished_at = timezone.now()
            locked.save(
                update_fields=[
                    "receipts",
                    "tool_calls",
                    "model",
                    "prompt_version",
                    "tokens_in",
                    "tokens_out",
                    "cost_usd",
                    "decisions",
                    "guard_refusals",
                    "rejection",
                    "state",
                    "stop_reason",
                    "reply_text",
                    "choices",
                    "finished_at",
                ]
            )
        if response.outcome == "handed_off":
            reason = (
                STOP_REASONS[response.stop_reason]
                if response.stop_reason is not None
                else ReasonCode.AGENT_SCHEMA_INVALID
            )
            summary = response.proposed_handoff_summary or ""
            if reason in ON_PURPOSE and not (
                turn.conversation.surface == AgentSurface.CHAT.value
                and response.reply.strip()
                and summary.strip()
                and len(summary) <= settings.THRESHOLDS.agent.max_handoff_summary_chars
            ):
                reason = ReasonCode.AGENT_SCHEMA_INVALID
            elif reason in ON_PURPOSE and any(step.injection_flagged for step in response.steps):
                reason = ReasonCode.AGENT_INJECTION_IN_RESULT
            self._hand_off(
                turn.id,
                reason,
                text=response.reply,
                summary=summary,
                draft=self.ticket_draft_of(response),
            )

    # ── handing off (BR-F15-13, BR-F15-14, FR-F15-016) ──

    @staticmethod
    def ticket_draft_of(response: AgentTurnResponse) -> tuple[str, str]:
        """The ticket the response drafts, when it is one a person could submit; blank otherwise
        (ADR-0059)."""
        try:
            draft = TicketIn(
                subject=response.proposed_ticket_subject or "",
                body=response.proposed_ticket_body or "",
            )
        except ValidationError:
            return "", ""
        return draft.subject, draft.body

    def _hand_off(
        self,
        turn_id: uuid.UUID,
        reason: ReasonCode,
        *,
        text: str = "",
        summary: str = "",
        draft: tuple[str, str] = ("", ""),
    ) -> None:
        """Ends a running turn with `reason` and its message in the message's language, or, for a
        hand-off in `ON_PURPOSE`, the model's `text` and its `summary` for staff; on the chat surface, a
        turn whose masking failed or that holds critical PII becomes a ticket at once."""
        with transaction.atomic():
            turn = (
                AgentTurn.objects.select_for_update()
                .select_related("conversation__user")
                .filter(id=turn_id, state=AgentTurnState.RUNNING.value)
                .first()
            )
            if turn is None:
                return
            agent_steps.abandon(turn.id)
            conversation = turn.conversation
            user = conversation.user
            turn.state = AgentTurnState.HANDED_OFF.value
            turn.stop_reason = reason.value
            if reason in ON_PURPOSE:
                turn.reply_text = text
                turn.proposed_handoff_summary = summary
                turn.proposed_ticket_subject, turn.proposed_ticket_body = draft
            else:
                turn.reply_text = HANDOFF_TEXT[reason][turn.language()]
            turn.finished_at = timezone.now()
            turn.save(
                update_fields=[
                    "state",
                    "stop_reason",
                    "reply_text",
                    "proposed_handoff_summary",
                    "proposed_ticket_subject",
                    "proposed_ticket_body",
                    "finished_at",
                ]
            )
            if reason in _ENDS_CONVERSATION:
                self.end(conversation, _ENDS_CONVERSATION[reason])
            origin = AgentOrigin(conversation.id, turn.id, "").audit_fields()
            ticket = None
            if conversation.surface == AgentSurface.CHAT.value and reason in TICKET_AT_ONCE:
                ticket = self._open_ticket(turn, reason, origin)
            if reason is ReasonCode.AGENT_PII_CRITICAL:
                security_alerts.raise_(
                    AlertKind.PII_CRITICAL,
                    ticket=ticket,
                    subject_user=user,
                    reason=reason.value,
                    payload=origin,
                )
            AuditLog.objects.record(
                "agent_turn_handed_off",
                actor_type="system",
                ticket_id=ticket.id if ticket else None,
                payload={
                    "reason": reason.value,
                    "ticket_public_id": ticket.public_id if ticket else None,
                    **origin,
                },
            )
        if ticket is not None:
            ticket_intake.queue(ticket)

    def open_ticket(
        self,
        user: User,
        turn_id: uuid.UUID,
        ticket_in: TicketIn | None = None,
        support_may_start: Sequence[str] = (),
    ) -> AgentTurn:
        """Opens the ticket a turn offers its person, once however often it is asked
        (FR-F15-016): with the subject and body they sent, else the model's draft, else the
        turn's message (ADR-0059); keeps which prepared starts they let support carry out."""
        with transaction.atomic():
            turn = (
                AgentTurn.objects.of_user(user)
                .select_for_update(of=("self",))
                .select_related("conversation__user", "handoff_ticket")
                .filter(id=turn_id)
                .first()
            )
            if turn is None:
                raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such turn")
            if turn.handoff_ticket_id is not None:
                return turn
            if not turn.offers_ticket():
                raise AgentError(409, AgentRefusal.NO_TICKET_OFFERED, "this turn offers no ticket")
            origin = AgentOrigin(turn.conversation_id, turn.id, "").audit_fields()
            reason = (
                ReasonCode(turn.stop_reason) if turn.stop_reason else ReasonCode.AGENT_UNRESOLVED
            )
            if ticket_in is None and turn.has_ticket_draft():
                subject, body = turn.ticket_draft()
                ticket_in = TicketIn(subject=subject, body=body)
            turn.support_may_start = [s for s in turn.prepared_starts() if s in support_may_start]
            turn.save(update_fields=["support_may_start"])
            ticket = self._open_ticket(turn, reason, origin, ticket_in)
            AuditLog.objects.record(
                "agent_handoff_ticket_requested",
                actor_type="human",
                actor_id=user.id,
                ticket_id=ticket.id,
                payload={
                    "ticket_public_id": ticket.public_id,
                    "drafted": turn.has_ticket_draft(),
                    "edited": ticket_in is not None
                    and (ticket_in.subject, ticket_in.body) != turn.ticket_draft(),
                    "support_may_start": turn.support_may_start,
                    **origin,
                },
            )
        ticket_intake.queue(ticket)
        return turn

    def draft_ticket(self, user: User, turn_id: uuid.UUID) -> AgentTurn:
        """Drafts the ticket a turn offers its person when the turn wrote none, once however
        often it is asked; a failed draft leaves the turn's message on offer (ADR-0073)."""
        turn = (
            AgentTurn.objects.of_user(user)
            .select_related("conversation")
            .filter(id=turn_id)
            .first()
        )
        if turn is None:
            raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such turn")
        if not turn.offers_ticket():
            raise AgentError(409, AgentRefusal.NO_TICKET_OFFERED, "this turn offers no ticket")
        if not turn.ticket_draftable():
            return turn
        request = TicketDraftRequest(
            language=turn.language().value, turns=[*self.earlier_turns(turn), self.as_drafted(turn)]
        )
        try:
            response = ai_engine.draft_ticket(request)
            draft = TicketIn(subject=response.subject, body=response.body)
        except (AIEngineUnavailable, ValidationError) as failure:
            logger.warning("agent turn %s: no ticket draft: %s", turn.id, type(failure).__name__)
            return turn
        AgentTurn.objects.filter(
            id=turn.id, proposed_ticket_subject="", handoff_ticket__isnull=True
        ).update(proposed_ticket_subject=draft.subject, proposed_ticket_body=draft.body)
        turn.refresh_from_db()
        return turn

    @staticmethod
    def as_drafted(turn: AgentTurn) -> AgentEarlierTurn:
        """The turn as its ticket's draft reads it: its message, and its own reply unless it
        handed off on a failure or read text the injection screen flagged."""
        flagged = AgentStep.objects.filter(turn=turn, injection_flagged=True).exists()
        shows_reply = turn.state == AgentTurnState.REPLIED.value or turn.needs_staff()
        return AgentEarlierTurn(
            message_masked=turn.message_masked,
            reply=turn.reply_text if shows_reply and not flagged else "",
        )

    def kb_searched(self, origin: AgentOrigin | None, pages: int) -> None:
        """Counts the passages an agent turn's knowledge-base search found with the confidence
        an auto-reply needs; a search that failed found none (ADR-0053)."""
        if origin is None:
            return
        AgentTurn.objects.filter(id=origin.turn).update(
            kb_pages_found=Coalesce(F("kb_pages_found"), Value(0)) + pages
        )

    def _open_ticket(
        self,
        turn: AgentTurn,
        reason: ReasonCode,
        origin: dict[str, str],
        ticket_in: TicketIn | None = None,
    ) -> Ticket:
        """Opens the turn's hand-off ticket and links it to the turn; the caller queues it."""
        ticket = ticket_intake.open_for_agent(
            turn,
            cast(AgentHandoffReason, reason.value),
            conversations.current(turn.conversation.user),
            origin,
            ticket_in,
        )
        turn.handoff_ticket = ticket
        turn.save(update_fields=["handoff_ticket"])
        conversations.after_submit(ticket)
        return ticket

    # ── ending ──

    def end(
        self,
        conversation: AgentConversation,
        reason: AgentConversationEnd,
        idle_before: datetime | None = None,
    ) -> bool:
        """Ends an active conversation; False when it had already ended, or when `idle_before`
        is given and it has had a message or a turn in flight since."""
        now = timezone.now()
        candidates = AgentConversation.objects.filter(
            id=conversation.id, state=AgentConversationState.ACTIVE.value
        )
        if idle_before is not None:
            candidates = candidates.filter(last_activity_at__lte=idle_before).exclude(
                turns__state__in=(AgentTurnState.QUEUED.value, AgentTurnState.RUNNING.value)
            )
        if not candidates.update(
            state=AgentConversationState.ENDED.value, ended_at=now, end_reason=reason.value
        ):
            return False
        conversation.refresh_from_db(fields=["state", "ended_at", "end_reason"])
        return True

    def end_by_user(self, user: User, conversation_id: uuid.UUID) -> None:
        conversation = AgentConversation.objects.of_user(user).filter(id=conversation_id).first()
        if conversation is None:
            raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such conversation")
        self.end(conversation, AgentConversationEnd.USER)

    def delete_by_user(self, user: User, conversation_id: uuid.UUID) -> None:
        """Deletes one of `user`'s conversations, unless a turn in it is still running."""
        with transaction.atomic():
            conversation = (
                AgentConversation.objects.of_user(user)
                .select_for_update()
                .filter(id=conversation_id)
                .first()
            )
            if conversation is None:
                raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such conversation")
            if conversation.turns.unfinished().exists():
                raise AgentError(
                    409,
                    AgentRefusal.TURN_RUNNING,
                    "the assistant is still working on a message",
                )
            conversation.delete()

    def delete_many_by_user(self, user: User, conversation_ids: list[uuid.UUID]) -> int:
        """Deletes each of `user`'s conversations in `conversation_ids`; refuses the batch if any
        selected conversation still has a turn running."""
        unique_ids = list(dict.fromkeys(conversation_ids))
        if not unique_ids:
            return 0
        with transaction.atomic():
            owned = list(
                AgentConversation.objects.of_user(user)
                .select_for_update()
                .filter(id__in=unique_ids)
            )
            if any(c.turns.unfinished().exists() for c in owned):
                raise AgentError(
                    409,
                    AgentRefusal.TURN_RUNNING,
                    "the assistant is still working on a message",
                )
            ids_to_delete = [c.id for c in owned]
            if not ids_to_delete:
                return 0
            AgentConversation.objects.filter(id__in=ids_to_delete).delete()
            return len(ids_to_delete)

    def dismiss(self, user: User, action_id: uuid.UUID) -> None:
        """The user dismisses a pending action of theirs."""
        action = AgentAction.objects.of_user(user).filter(id=action_id).first()
        if action is None:
            raise AgentError(404, AgentRefusal.NOT_PENDING, "no such action")
        if not AgentAction.objects.filter(
            id=action.id, state=AgentActionState.PENDING.value
        ).update(
            state=AgentActionState.DISMISSED.value, resolved_at=timezone.now(), resolved_by=user
        ):
            raise AgentError(409, AgentRefusal.NOT_PENDING, "this action is no longer pending")
        sync_pending_actions(action.turn_id)

    # ── agent.sweep (FR-F15-019) ──

    def sweep(self, now: datetime | None = None) -> SweepResult:
        """Expires pending actions past their time, supersedes stale ones, ends idle
        conversations, and hands off turns queued or running longer than their token lives."""
        now = now or timezone.now()
        th = settings.THRESHOLDS.agent
        expired_qs = AgentAction.objects.filter(
            state=AgentActionState.PENDING.value, expires_at__lte=now
        )
        expired_turn_ids = list(expired_qs.values_list("turn_id", flat=True).distinct())
        expired = expired_qs.update(state=AgentActionState.EXPIRED.value, resolved_at=now)
        for turn_id in expired_turn_ids:
            sync_pending_actions(turn_id)
        superseded = agent_actions.supersede_stale(now)
        idle_before = now - timedelta(minutes=th.conversation_idle_minutes)
        ended = (
            AgentConversation.objects.active()
            .filter(last_activity_at__lte=idle_before)
            .exclude(turns__state__in=(AgentTurnState.QUEUED.value, AgentTurnState.RUNNING.value))
        )
        ended_count = 0
        for conversation in ended:
            ended_count += self.end(
                conversation, AgentConversationEnd.IDLE, idle_before=idle_before
            )
        cutoff = now - timedelta(seconds=th.token_ttl_seconds)
        stuck = [
            turn_id
            for turn_id in AgentTurn.objects.filter(
                state=AgentTurnState.QUEUED.value, queued_at__lte=cutoff
            ).values_list("id", flat=True)
            if AgentTurn.objects.filter(id=turn_id, state=AgentTurnState.QUEUED.value).update(
                state=AgentTurnState.RUNNING.value, started_at=now
            )
        ]
        stuck += AgentTurn.objects.filter(
            state=AgentTurnState.RUNNING.value, started_at__lte=cutoff
        ).values_list("id", flat=True)
        for turn_id, pii_level in AgentTurn.objects.filter(id__in=stuck).values_list(
            "id", "pii_level"
        ):
            self._hand_off(
                turn_id, _UNREAD.get(PIILevel(pii_level), ReasonCode.AGENT_ENGINE_UNAVAILABLE)
            )
        return SweepResult(expired, superseded, ended_count, len(stuck))


agent_turns = AgentTurns()
