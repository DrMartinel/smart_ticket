"""HITL queue + eval data — spec §3.4."""

from __future__ import annotations


from enum import StrEnum

from django.conf import settings
from django.db import models, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.core.errors import CodedError
from apps.core.models import BaseModel
from apps.tickets.domain.router import Branch, ReviewQueue
from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.kb.models import KbArticle
from apps.tickets.models import AiRun, RoutingDecision, Ticket


class ReviewAction(StrEnum):
    APPROVE = "approve"
    EDIT_AND_SEND = "edit_and_send"
    REJECT = "reject"
    REROUTE = "reroute"
    ESCALATE = "escalate"


class Verdict(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong"
    PARTIAL = "partial"
    NOT_APPLICABLE = "not_applicable"


class ReviewError(Exception):
    pass


class ReviewRefusal(StrEnum):
    ALREADY_DECIDED = "review_already_decided"


class AlreadyDecidedError(CodedError, ReviewError):
    """A decision on a review someone already decided."""

    def __init__(self) -> None:
        super().__init__(409, ReviewRefusal.ALREADY_DECIDED, "this review is already decided")


# Queues of blocked tickets: their content is the attack or the secret (F8, BR-F8-07).
SECURITY_QUEUES = frozenset({"injection", "pii_verify"})


class ReviewItemManager(models.Manager["ReviewItem"]):
    def for_queue(
        self, *, queue: str | None, state: str, security: bool = False
    ) -> QuerySet[ReviewItem]:
        """The HITL queue (spec §3.4): most urgent first (priority 1 = blocked,
        escalated or mask-failed), then longest-waiting first within a
        priority. The blocked tickets' queues only for `security` (BR-F8-07)."""
        qs = self.select_related("ticket", "ai_run", "comment").filter(state=state)
        if not security:
            qs = qs.exclude(queue__in=SECURITY_QUEUES)
        if queue:
            qs = qs.filter(queue=queue)
        return qs.order_by("priority", "created_at")

    def open_security(self) -> QuerySet[ReviewItem]:
        """The items still open in a security queue (F8)."""
        return self.filter(queue__in=SECURITY_QUEUES, state__in=ReviewItem.OPEN_STATES)

    def waiting_to_route(self) -> QuerySet[ReviewItem]:
        """The unclaimed `low_confidence` reviews of unowned tickets whose latest decision sent
        them to review and whose only open review this is (ADR-0066)."""
        latest = RoutingDecision.objects.filter(ticket=models.OuterRef("ticket")).order_by(
            "-decided_at"
        )
        others = ReviewItem.objects.filter(
            ticket=models.OuterRef("ticket"), state__in=ReviewItem.OPEN_STATES
        ).exclude(pk=models.OuterRef("pk"))
        return (
            self.select_related("ai_run")
            .annotate(latest_branch=models.Subquery(latest.values("branch")[:1]))
            .filter(
                ~models.Exists(others),
                queue=ReviewQueue.LOW_CONFIDENCE.value,
                state="pending",
                comment__isnull=True,
                ai_run__isnull=False,
                ticket__status="pending_review",
                ticket__assigned_to__isnull=True,
                latest_branch=Branch.HITL.value,
            )
            .order_by("created_at")
        )


class ReviewItem(BaseModel):
    OPEN_STATES = ("pending", "claimed")

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="review_items")
    ai_run = models.ForeignKey(
        AiRun, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    queue = models.CharField(max_length=30, choices=[(q.value, q.value) for q in ReviewQueue])
    # A comment whose masking failed (F3 UC-F3-03 3y); None for a ticket's routing review.
    comment = models.ForeignKey(
        "tickets.TicketComment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="review_items",
    )
    priority = models.SmallIntegerField(default=3)
    state = models.CharField(max_length=20, default="pending")
    claimed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    claimed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "review_items"

    objects = ReviewItemManager()

    @property
    def is_open(self) -> bool:
        """Whether the item still waits for a person."""
        return self.state in self.OPEN_STATES

    def permissions_to_decide(self) -> list[Permission]:
        """Every permission its decider needs: the blocked tickets' queues are security's, and a
        runbook is decided by someone who may run it."""
        needed = [Permission.REVIEW_QUEUE_WORK]
        if self.queue in SECURITY_QUEUES:
            needed.append(Permission.SECURITY_QUEUE_WORK)
        if self.queue == ReviewQueue.RUNBOOK_APPROVAL.value:
            needed.append(Permission.RUNBOOKS_EXECUTE)
        return needed

    def may_be_decided_by(self, user: User) -> bool:
        access = Access.of(user)
        return all(access.holds(p) for p in self.permissions_to_decide())

    @transaction.atomic
    def claim(self, actor: User) -> ReviewItem:
        if self.state != "pending":
            raise ReviewError(f"review item {self.id} is not pending (state={self.state})")
        self.state = "claimed"
        self.claimed_by = actor
        self.claimed_at = timezone.now()
        self.save(update_fields=["state", "claimed_by", "claimed_at"])
        return self


class DecidedVia(StrEnum):
    HUMAN = "human"


class ReviewDecision(BaseModel):
    """One human decision = one training label. Spec §3.4: "câu hỏi cụ
    thể, không phải nút Approve" — this is why the fields below are
    specific verdicts, not a single approve/reject boolean."""

    review_item = models.ForeignKey(ReviewItem, on_delete=models.CASCADE, related_name="decisions")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    kb_verdict = models.CharField(
        max_length=20, choices=[(v.value, v.value) for v in Verdict], null=True, blank=True
    )
    category_verdict = models.CharField(max_length=20, null=True, blank=True)  # correct|wrong
    corrected_category = models.CharField(max_length=20, null=True, blank=True)
    corrected_tags = models.JSONField(null=True, blank=True)
    corrected_kb = models.ForeignKey(
        KbArticle, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    action_taken = models.CharField(
        max_length=20, choices=[(a.value, a.value) for a in ReviewAction]
    )
    override_reason = models.TextField(null=True, blank=True)  # REQUIRED when action != approve

    time_spent_sec = models.IntegerField()  # detects approval fatigue
    decided_at = models.DateTimeField(auto_now_add=True)
    # Who made the decision: always a person (ADR-0046 §7).
    decided_via = models.CharField(
        max_length=10,
        choices=[(v.value, v.value) for v in DecidedVia],
        default=DecidedVia.HUMAN.value,
    )
    from_agent_action = models.ForeignKey(
        "agent.AgentAction", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta(BaseModel.Meta):
        db_table = "review_decisions"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(decided_via=DecidedVia.HUMAN.value),
                name="review_decision_decided_by_a_person",
            )
        ]


class EvalCandidate(BaseModel):
    """Auto-generated golden-set candidate from any human override — spec
    §12.4's free-label loop."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="eval_candidates")
    source = models.CharField(
        max_length=30
    )  # human_override|reroute|reopen|low_rating|refusal_spike
    ai_prediction = models.JSONField()
    human_truth = models.JSONField()
    promoted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "eval_candidates"
