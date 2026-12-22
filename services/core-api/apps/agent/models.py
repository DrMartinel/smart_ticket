"""An agent conversation, its turns and their tool calls, and what a turn leaves for a person: a
call waiting for the user's confirmation, or a draft a person applies (F15, ADR-0046)."""

from __future__ import annotations

import unicodedata
import uuid
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models
from django.db.models import F, Prefetch
from django.utils import timezone

from apps.accounts.models import Language
from apps.agent.domain.vocabulary import ON_PURPOSE, SOMETHING_ELSE
from apps.core.models import BaseModel
from apps.infra.models import InfraQuery
from apps.tickets.domain.router import AGENT_HANDOFF_REASONS, ReasonCode

if TYPE_CHECKING:
    from apps.accounts.models import User
    from infrastructure.dtos import AgentChoice


def _choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


# The longest concrete path an agent action can hold.
PATH_MAX_LENGTH = 300
TOOL_MAX_LENGTH = 40
METHOD_MAX_LENGTH = 8


class AgentSurface(StrEnum):
    CHAT = "chat"
    CONSOLE = "console"


class AgentConversationState(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"


class AgentConversationEnd(StrEnum):
    IDLE = "idle"
    USER = "user"
    INJECTION = "injection"
    MASK_FAILED = "mask_failed"


class AgentTurnState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    REPLIED = "replied"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    HANDED_OFF = "handed_off"


class AgentStepOutcome(StrEnum):
    RUNNING = "running"
    OK = "ok"
    REFUSED = "refused"
    CONFIRMATION_REQUIRED = "confirmation_required"
    DRAFTED = "drafted"
    FAILED = "failed"
    UNKNOWN = "unknown"


class AgentConversationQuerySet(models.QuerySet["AgentConversation"]):
    def active(self) -> AgentConversationQuerySet:
        return self.filter(state=AgentConversationState.ACTIVE.value)

    def of_user(self, user: User) -> AgentConversationQuerySet:
        return self.filter(user=user)

    def summarised(self) -> AgentConversationQuerySet:
        """Each conversation with its turn count and first masked message."""
        first = AgentTurn.objects.filter(conversation=models.OuterRef("pk")).order_by("seq")
        return self.annotate(
            turn_count=models.Count("turns"),
            first_message=models.Subquery(first.values("message_masked")[:1]),
        )


class AgentConversation(BaseModel):
    """One person's exchange with the agent on one surface."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_conversations"
    )
    surface = models.CharField(max_length=10, choices=_choices(AgentSurface))
    state = models.CharField(
        max_length=10,
        choices=_choices(AgentConversationState),
        default=AgentConversationState.ACTIVE.value,
    )
    chat_conversation = models.ForeignKey(
        "chat.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_conversations",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    last_activity_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(
        max_length=12, choices=_choices(AgentConversationEnd), blank=True, default=""
    )

    objects = AgentConversationQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "agent_conversations"
        indexes = [models.Index(fields=["user", "state"])]

    def is_active(self) -> bool:
        return self.state == AgentConversationState.ACTIVE.value


class AgentTurnQuerySet(models.QuerySet["AgentTurn"]):
    def of_user(self, user: User) -> AgentTurnQuerySet:
        return self.filter(conversation__user=user)

    def leading_to(self, turn: AgentTurn) -> AgentTurnQuerySet:
        """The turns of `turn`'s conversation up to and including it, oldest first (ADR-0059)."""
        return self.filter(conversation_id=turn.conversation_id, seq__lte=turn.seq).order_by("seq")

    def with_receipts(self) -> AgentTurnQuerySet:
        """The turns with their conversation, hand-off ticket, steps and infra queries, oldest
        first."""
        return self.select_related("conversation", "handoff_ticket").prefetch_related(
            Prefetch("infra_queries", queryset=InfraQuery.objects.order_by("created_at")),
            Prefetch(
                "steps", queryset=AgentStep.objects.select_related("infra_query").order_by("seq")
            ),
        )

    def unfinished(self) -> AgentTurnQuerySet:
        return self.filter(state__in=(AgentTurnState.QUEUED.value, AgentTurnState.RUNNING.value))

    def count_step(
        self,
        turn_id: uuid.UUID,
        step: int | None,
        *,
        read: bool,
        cap: int | None,
        free_reads: int,
    ) -> bool:
        """Counts a call of the turn as a read or a write; False once it has made `cap` of them,
        never with no cap (FR-F15-015, F17 FR-F17-011). Up to `free_reads` reads in the step of
        the turn's last counted write are free."""
        rows = self.filter(id=turn_id)
        if read and step is not None:
            free = rows.filter(counted_step=step, step_free_reads__lt=free_reads)
            if free.update(step_free_reads=F("step_free_reads") + 1):
                return True
        field = "read_calls" if read else "write_calls"
        if cap is not None:
            rows = rows.filter(**{f"{field}__lt": cap})
        update: dict[str, Any] = {field: F(field) + 1}
        if not read and step is not None:
            update |= {"counted_step": step, "step_free_reads": 0}
        return bool(rows.update(**update))

    def pii_map_of(self, conversation_id: uuid.UUID) -> dict[str, str]:
        """Every placeholder the conversation's turns masked, with its quarantine ref; a later
        turn's ref wins a placeholder two turns share."""
        merged: dict[str, str] = {}
        for pii_map in (
            self.filter(conversation_id=conversation_id)
            .order_by("seq")
            .values_list("pii_map", flat=True)
        ):
            merged |= pii_map
        return merged


# The letters Vietnamese is written with and English is not: its extra vowels, đ, and tone marks.
_VIETNAMESE_LETTERS = frozenset(
    "ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ"
)
# Hand-offs whose ticket opens with the hand-off: masking failed, or the message holds critical PII.
TICKET_AT_ONCE = frozenset({ReasonCode.AGENT_MASK_FAILED, ReasonCode.AGENT_PII_CRITICAL})
# Hand-offs whose ticket opens only when the person asks for it.
TICKET_ON_REQUEST = AGENT_HANDOFF_REASONS - TICKET_AT_ONCE
# Hand-offs whose ticket is offered with the turn's message, never a draft (ADR-0073).
UNDRAFTED = frozenset({ReasonCode.AGENT_INJECTION_DETECTED, ReasonCode.AGENT_INJECTION_IN_RESULT})
# The kind of the button every choice card ends with (BR-F15-22).
SOMETHING_ELSE_KIND = "something_else"


class AgentTurn(BaseModel):
    """One message to the agent and what the agent did with it."""

    conversation = models.ForeignKey(
        AgentConversation, on_delete=models.CASCADE, related_name="turns"
    )
    seq = models.PositiveIntegerField()
    message_masked = models.TextField()
    pii_level = models.CharField(max_length=20)
    pii_map = models.JSONField(default=dict)
    page_context = models.JSONField(null=True, blank=True)
    # The sign-in the turn's agent token is minted from (BR-F15-02).
    session_family = models.UUIDField()
    state = models.CharField(
        max_length=24, choices=_choices(AgentTurnState), default=AgentTurnState.QUEUED.value
    )
    # A ReasonCode value when the turn handed off.
    stop_reason = models.CharField(max_length=40, null=True, blank=True)
    reply_text = models.TextField(blank=True, default="")
    # The choice card the reply showed: kind, id and label per button, "Something else" last.
    choices = models.JSONField(null=True, blank=True)
    # The model's summary of what a `needs_staff` turn asked for, for staff only (BR-F15-25).
    proposed_handoff_summary = models.TextField(null=True, blank=True)
    # The ticket the model drafted for its person at a hand-off, blank for none (ADR-0059).
    proposed_ticket_subject = models.TextField(blank=True, default="")
    proposed_ticket_body = models.TextField(blank=True, default="")
    receipts = models.JSONField(default=list)
    tool_calls = models.PositiveIntegerField(default=0)
    write_calls = models.PositiveIntegerField(default=0)
    read_calls = models.PositiveIntegerField(default=0)
    # The step of the turn's last counted write, 0 before any, and the free reads made in it
    # (F17 FR-F17-011).
    counted_step = models.PositiveIntegerField(default=0)
    step_free_reads = models.PositiveIntegerField(default=0)
    model = models.CharField(max_length=100, blank=True, default="")
    prompt_version = models.CharField(max_length=50, blank=True, default="")
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    # Jev's choice of each step (step, option, confidence), under AGENT_DECIDER=jev (ADR-0052).
    decisions = models.JSONField(default=list, blank=True)
    # Each refusal of the agent's guard: step, rule, subject (ADR-0054).
    guard_refusals = models.JSONField(default=list, blank=True)
    # The passages the turn's knowledge-base searches found with the confidence an auto-reply
    # needs; None when it searched none.
    kb_pages_found = models.PositiveIntegerField(null=True, blank=True)
    # Why the model's last written action was invalid, on a `schema_invalid` hand-off; staff only.
    rejection = models.TextField(blank=True, default="")
    # Pending confirm actions still waiting from this turn (ADR-0047).
    pending_actions = models.PositiveSmallIntegerField(default=0)
    handoff_ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # The servers whose prepared start the person let support carry out when they sent the ticket.
    support_may_start = models.JSONField(default=list, blank=True)
    queued_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = AgentTurnQuerySet.as_manager()

    def language(self) -> Language:
        """The language the message is written in: Vietnamese if it has a Vietnamese letter."""
        letters = set(unicodedata.normalize("NFC", self.message_masked).lower())
        return Language.VI if letters & _VIETNAMESE_LETTERS else Language.EN

    class Meta(BaseModel.Meta):
        db_table = "agent_turns"
        constraints = [
            models.UniqueConstraint(fields=["conversation", "seq"], name="agent_turns_seq_unique")
        ]

    def is_finished(self) -> bool:
        return self.state not in (AgentTurnState.QUEUED.value, AgentTurnState.RUNNING.value)

    def has_ticket_draft(self) -> bool:
        """Whether the model drafted this turn's ticket at its hand-off (ADR-0059)."""
        return bool(self.proposed_ticket_subject.strip() and self.proposed_ticket_body.strip())

    def ticket_draft(self) -> tuple[str, str]:
        """The subject and body the turn's ticket is offered with: the model's draft, or else its
        message on one line and in full (ADR-0059)."""
        from apps.chat.services.turns import subject_of

        if self.has_ticket_draft():
            return self.proposed_ticket_subject, self.proposed_ticket_body
        return subject_of(self.message_masked), self.message_masked

    def ticket_draftable(self) -> bool:
        """Whether the ticket the turn offers may still be drafted for its person: it has no
        draft, and the turn did not stop on text the injection screen flagged (ADR-0073)."""
        return (
            self.offers_ticket()
            and not self.has_ticket_draft()
            and self.stop_reason not in {reason.value for reason in UNDRAFTED}
        )

    def prepared_starts(self) -> list[str]:
        """The servers whose latest action in the conversation, up to this turn, is a start
        prepared for the person and neither dismissed nor carried out."""
        latest = {
            a.target_ref: a
            for a in AgentAction.objects.filter(
                conversation_id=self.conversation_id,
                turn__seq__lte=self.seq,
                target_kind=AgentTargetKind.SERVER.value,
            ).order_by("turn__seq", "created_at")
        }
        return [server for server, action in latest.items() if action.is_open_start()]

    def offers_ticket(self) -> bool:
        """Whether the turn, on the chat surface, waits for its person to ask for a ticket: it
        handed off, or it replied without a card after its knowledge-base searches found no
        page (ADR-0053)."""
        if (
            self.handoff_ticket_id is not None
            or self.conversation.surface != AgentSurface.CHAT.value
        ):
            return False
        if self.state == AgentTurnState.HANDED_OFF.value:
            return self.stop_reason in TICKET_ON_REQUEST
        return (
            self.state == AgentTurnState.REPLIED.value and self.found_no_page() and not self.choices
        )

    def found_no_page(self) -> bool:
        """Whether the turn searched the knowledge base and every search found no page."""
        return self.kb_pages_found == 0

    def needs_staff(self) -> bool:
        """Whether the turn handed off on purpose: for a change none of its person's tools makes,
        or a problem its tools and the knowledge base did not resolve."""
        return self.stop_reason in {reason.value for reason in ON_PURPOSE}

    def ran_a_read(self) -> bool:
        """Whether the turn read anything before it ended."""
        return self.read_calls > 0

    def card_of(self, choices: list[AgentChoice]) -> list[dict[str, str | None]] | None:
        """The card a reply with `choices` shows: one button each, then "Something else" in the
        message's language; none without choices."""
        if not choices:
            return None
        something_else = {
            "kind": SOMETHING_ELSE_KIND,
            "id": None,
            "label": SOMETHING_ELSE[self.language()],
        }
        return [choice.model_dump(mode="json") for choice in choices] + [something_else]

    def offered(self) -> list[dict[str, str | None]]:
        """The choices the reply's card offered, without "Something else"."""
        return [c for c in self.choices or [] if c["kind"] != SOMETHING_ELSE_KIND]


class AgentStep(BaseModel):
    """One tool call of a turn: what was sent and what core-api answered. No result body. The
    gate writes it as the call is made; the turn's final response completes it."""

    turn = models.ForeignKey(AgentTurn, on_delete=models.CASCADE, related_name="steps")
    seq = models.PositiveIntegerField()
    tool = models.CharField(max_length=TOOL_MAX_LENGTH)
    arguments_masked = models.JSONField(default=dict)
    method = models.CharField(max_length=METHOD_MAX_LENGTH)
    path = models.CharField(max_length=PATH_MAX_LENGTH)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=24, choices=_choices(AgentStepOutcome))
    injection_flagged = models.BooleanField(default=False)
    started_at = models.DateTimeField(default=timezone.now)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    # The items the result held, None for a result that is not a listing.
    rows = models.PositiveIntegerField(null=True, blank=True)
    # One line on what the result held, from its numbers only.
    finding = models.TextField(blank=True, default="")
    # Short safe identifier of the single resource the step acted on (e.g. server name or ticket id).
    resource = models.CharField(max_length=120, blank=True, default="")
    # The infra query row recorded during this step, when it queried the cloud or observability.
    infra_query = models.ForeignKey(
        InfraQuery, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    action = models.ForeignKey(
        "AgentAction", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta(BaseModel.Meta):
        db_table = "agent_steps"
        constraints = [
            models.UniqueConstraint(fields=["turn", "seq"], name="agent_steps_seq_unique")
        ]


class AgentActionKind(StrEnum):
    CONFIRM = "confirm"
    DRAFT = "draft"


class AgentActionState(StrEnum):
    PENDING = "pending"
    APPLIED = "applied"
    DISMISSED = "dismissed"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"
    OUTCOME_UNKNOWN = "outcome_unknown"


class AgentTargetKind(StrEnum):
    """What an action is about, as its route declares (F16 BR-F16-05, F17 §g)."""

    TICKET = "ticket"
    REVIEW_ITEM = "review_item"
    RUNBOOK_EXECUTION = "runbook_execution"
    INCIDENT = "incident"
    KB_DRAFT = "kb_draft"
    SERVER = "server"
    VOLUME = "volume"
    SECURITY_GROUP = "security_group"


# The route a customer's own start of a server is prepared on.
START_MY_SERVER_ROUTE = "api/requester/infra/servers/<server_id>/start"


class AgentActionQuerySet(models.QuerySet["AgentAction"]):
    def of_user(self, user: User) -> AgentActionQuerySet:
        return self.filter(user=user)

    def narrowed(
        self,
        state: AgentActionState | None,
        kind: AgentActionKind | None,
        ticket: str | None,
        review_item: uuid.UUID | None,
        target_kind: AgentTargetKind | None,
        target_ref: str | None,
    ) -> AgentActionQuerySet:
        """The actions in `state`, of `kind`, on `ticket`, on `review_item` or on the target
        `target_kind` and `target_ref` name, newest first."""
        rows = self
        if state is not None:
            rows = rows.filter(state=state.value)
        if kind is not None:
            rows = rows.filter(kind=kind.value)
        if ticket is not None:
            rows = rows.filter(target_kind="ticket", target_ref=ticket)
        if review_item is not None:
            rows = rows.filter(target_kind="review_item", target_ref=str(review_item))
        if target_kind is not None:
            rows = rows.filter(target_kind=target_kind.value)
        if target_ref is not None:
            rows = rows.filter(target_ref=target_ref)
        return rows.order_by("-created_at")


class AgentAction(BaseModel):
    """One route call an agent made on a `confirm` or `human_only` route, held for a person."""

    kind = models.CharField(max_length=10, choices=_choices(AgentActionKind))
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_actions"
    )
    conversation = models.ForeignKey(
        AgentConversation, on_delete=models.CASCADE, related_name="actions"
    )
    turn = models.ForeignKey(AgentTurn, on_delete=models.CASCADE, related_name="actions")
    tool = models.CharField(max_length=TOOL_MAX_LENGTH, blank=True, default="")
    method = models.CharField(max_length=METHOD_MAX_LENGTH)
    route = models.CharField(max_length=200)
    path = models.CharField(max_length=PATH_MAX_LENGTH)
    arguments = models.JSONField()
    arguments_sha256 = models.CharField(max_length=64)
    target_kind = models.CharField(
        max_length=20, choices=_choices(AgentTargetKind), blank=True, default=""
    )
    target_ref = models.CharField(max_length=64, blank=True, default="")
    # Position in this turn's grouped confirm actions (ADR-0047).
    group_seq = models.PositiveSmallIntegerField(default=1)
    state = models.CharField(
        max_length=16, choices=_choices(AgentActionState), default=AgentActionState.PENDING.value
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    objects = AgentActionQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "agent_actions"
        indexes = [
            models.Index(fields=["user", "state"]),
            models.Index(fields=["target_kind", "target_ref", "state"]),
        ]

    def is_open_start(self) -> bool:
        """Whether this is a server start prepared for a customer that they neither dismissed nor
        carried out."""
        return self.route == START_MY_SERVER_ROUTE and self.state in (
            AgentActionState.PENDING.value,
            AgentActionState.EXPIRED.value,
        )
