"""
Ticket, embedding, PII quarantine, AI run, routing decision, and incident
models. Table/column names mirror spec §3.1 / §3.3 / §3.5 exactly via
`db_table` — this is what lets infra/migrations/sql/*.sql (written against
those exact names) apply cleanly after these migrations run.
"""

from __future__ import annotations

import uuid

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from functools import reduce
from operator import or_
from typing import TYPE_CHECKING, Literal, cast

from django.conf import settings
from django.db import connection, models
from django.db.models import F, QuerySet, Window
from django.db.models import Max
from django.db.models.functions import Coalesce, Greatest, RowNumber, TruncDate
from django.utils import timezone
from pgvector.django import CosineDistance, VectorField

from apps.core.models import BaseModel
from apps.rollout.domain.vocabulary import BRANCH_FLAG, FlagState
from apps.infra.models import CustomerLookup
from apps.tickets.domain.insights import AgeRow, FlowDay, Share, TicketSummary, findings_of
from apps.tickets.domain.patterns import PIILevel
from apps.lifecycle.domain.vocabulary import PipelineStatus, Stage
from apps.tickets.domain.router import AGENT_HANDOFF_REASONS, Branch, ReasonCode, ReviewQueue
from apps.tickets.request_schema import RevealReason

from apps.accounts.models import Department, User
from apps.tickets.utils.crypto import QuarantineEntry

# The status key of a ticket waiting for its requester.
WAITING_ON_REQUESTER = "waiting_on_requester"
# Tickets past a deadline, and those warned about one, among `TicketManager.dated` ones.
LATE = models.Q(is_late=True)
WARNED = models.Q(is_late=False, is_warned=True)
# The status key of a ticket finished for good.
CLOSED = "closed"

_WITHHELD_PII = frozenset({PIILevel.MASK_FAILED.value, PIILevel.CRITICAL.value})

if TYPE_CHECKING:
    from apps.agent.models import AgentTurn
    from apps.lifecycle.models import WorkflowStatus
    from apps.review.models import ReviewItem


class IncidentStatus(StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"
    RESOLVED = "resolved"
    CLOSED = "closed"


# Incidents a new ticket can still join (BR-F7-02).
OPEN_INCIDENT_STATUSES = (IncidentStatus.PROPOSED, IncidentStatus.CONFIRMED)


class IncidentStage(StrEnum):
    """The public stage broadcasts show."""

    INVESTIGATING = "investigating"
    IDENTIFIED = "identified"
    MONITORING = "monitoring"
    RESOLVED = "resolved"


class IncidentManager(models.Manager["Incident"]):
    def next_public_id(self) -> str:
        # Backed by a dedicated Postgres sequence (apps/tickets/migrations/
        # 0002_sequences_and_sql.py), not a row count, so IDs stay monotonic and
        # collision-free under concurrent submission.
        with connection.cursor() as cur:
            cur.execute("SELECT nextval('incident_public_id_seq')")
            n = cast(tuple[int], cur.fetchone())[0]
        return f"INC-{timezone.now().year}-{n:04d}"

    def open(self) -> QuerySet[Incident]:
        return self.filter(status__in=[s.value for s in OPEN_INCIDENT_STATUSES])


class TicketSource(StrEnum):
    """Where a ticket came from. A chat question is a ticket from the start,
    so it is masked, analysed, routed and recorded like any other; what
    differs is only who is asked before a routed handoff to support is
    carried out (`pipeline.waits_for_requester`)."""

    FORM = "form"
    CHAT = "chat"
    HELP_BOX = "help_box"


class Incident(BaseModel):
    """§3.5. A mass-incident parent: proposed by the incident detector (§9) or
    declared by an incident manager, confirmed by one, broadcast to its
    requesters and resolved with its tickets (F7)."""

    public_id = models.CharField(max_length=32, unique=True)  # INC-2026-0007
    title = models.CharField(max_length=255)
    # Unknown when the detector proposes it (routing hasn't run); set at confirm.
    category = models.CharField(max_length=20, null=True, blank=True)
    service = models.CharField(max_length=120, blank=True, default="")
    severity = models.CharField(max_length=20)
    detected_by = models.CharField(max_length=30)  # density_detector|human
    # Counted from the active links (BR-F7-09); kept for display.
    ticket_count = models.IntegerField(default=0)
    detection_window_min = models.IntegerField(null=True, blank=True)
    baseline_rate = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)
    # {count, baseline, sigma} when the detector proposed it.
    detector = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=20,
        choices=[(s.value, s.value) for s in IncidentStatus],
        default=IncidentStatus.PROPOSED.value,
    )
    stage = models.CharField(
        max_length=15,
        choices=[(s.value, s.value) for s in IncidentStage],
        default=IncidentStage.INVESTIGATING.value,
    )
    eta = models.DateTimeField(null=True, blank=True)
    eta_unknown = models.BooleanField(default=False)
    # Mean embedding of the linked tickets: a new ticket joins by cosine to it (BR-F7-02).
    centroid = VectorField(dimensions=1024, null=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note_masked = models.TextField(blank=True, default="")
    dismiss_reason = models.TextField(blank=True, default="")
    # The incident's own P1 target, 24×7 from confirmation (BR-F7-10).
    target_resolve_at = models.DateTimeField(null=True, blank=True)
    target_breached_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "incidents"

    objects = IncidentManager()

    def __str__(self) -> str:
        return self.public_id

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_INCIDENT_STATUSES


@dataclass(frozen=True)
class IncidentVerdict:
    kind: Literal["unique", "duplicate", "mass_incident"]
    of: uuid.UUID | None = None  # ticket id, for duplicates
    parent: Incident | None = None
    baseline_rate: float | None = None


@dataclass(frozen=True)
class TicketPage:
    """A page of a staff view."""

    items: list[Ticket]
    total: int
    counts: dict[str, int]


@dataclass(frozen=True)
class TicketBoard:
    """Tickets by board column: the newest of each, and how many each holds."""

    items: list[Ticket]
    counts: dict[str, int]


class BoardColumn(StrEnum):
    """The columns of the staff board, over every workflow."""

    REVIEW = "review"
    TO_CLAIM = "to_claim"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class ScopeKind(StrEnum):
    """Whose tickets a staff tab holds."""

    MINE = "mine"
    TEAM = "team"
    SECURITY = "security"
    EVERYONE = "everyone"


@dataclass(frozen=True)
class StaffScope:
    """One staff tab: the person's own tickets, a team's, security's holds or everyone's."""

    kind: ScopeKind
    team: str = ""

    @classmethod
    def parse(cls, key: str) -> StaffScope | None:
        """The scope `key` names (`mine`, `team:<slug>`, `security`, `everyone`), else None."""
        kind, _, team = key.partition(":")
        if kind not in ScopeKind.__members__.values():
            return None
        if (kind == ScopeKind.TEAM) != bool(team):
            return None
        return cls(ScopeKind(kind), team)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.team}" if self.team else self.kind.value


@dataclass(frozen=True)
class ScopeTab:
    """A scope a person may open, what it is called and how many tickets it holds."""

    key: str
    label: str
    count: int


class StaffView(StrEnum):
    """The saved ticket lists staff work from."""

    WORK = "work"
    REVIEW = "review"
    MINE = "mine"
    OPEN = "open"
    RESOLVED = "resolved"
    ALL = "all"


class WorkStep(StrEnum):
    """What an open ticket needs next."""

    REVIEW = "review"
    TAKE = "take"
    WORK = "work"
    WAITING = "waiting"


@dataclass(frozen=True)
class StaffFilter:
    """What narrows a staff ticket list."""

    query: str = ""
    team: str = ""
    priority: str = ""
    step: WorkStep | None = None
    due_soon: bool = False
    owner: str = ""


# Review item states that still wait for a person.
class TicketManager(models.Manager["Ticket"]):
    def visible_to(self, user: User) -> QuerySet[Ticket]:
        """The tickets `user` may read as staff, the ones they passed on, and the ones they
        reported (FR-F14-004, ADR-0068)."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        readable = self.reach(user) | models.Q(reporter=user)
        access = Access.of(user)
        if access.holds(Permission.TICKETS_READ):
            readable |= access.passed_on()
        return self.filter(readable)

    def reach(self, user: User) -> models.Q:
        """The tickets `user`'s ticket-read grants cover, and the ones they own."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        return Access.of(user).ticket_filter(Permission.TICKETS_READ) | models.Q(assigned_to=user)

    def without_a_team(self) -> QuerySet[Ticket]:
        """Open tickets triage has decided that no team has."""
        from apps.lifecycle.domain.vocabulary import StatusKind

        return (
            self.filter(team__isnull=True, resolved_at__isnull=True)
            .exclude(status=PipelineStatus.NEW.value)
            .exclude(workflow_status__kind=StatusKind.COMPLETED.value)
            .order_by("created_at")
        )

    def in_department_of(self, user: User) -> QuerySet[Ticket]:
        """Tickets raised by people in the departments `user` heads, subtrees included; never a
        private tag's (ADR-0068)."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        from apps.categories.models import Tag

        departments = Access.of(user).department_ids(Permission.REQUESTER_DEPARTMENT_READ)
        private = list(Tag.objects.private_slugs())
        tickets = self.exclude(category__in=private).exclude(ticket_tags__tag__is_private=True)
        if departments is None:
            return tickets
        return tickets.filter(reporter__department_id__in=departments).distinct()

    def hidden_from(self, user: User, public_ids: set[str]) -> set[str]:
        """The tickets in `public_ids` that `user`'s `tickets:read` does not reach (ADR-0068)."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        named = self.filter(public_id__in=public_ids)
        readable = named.filter(Access.of(user).ticket_filter(Permission.TICKETS_READ))
        return set(named.values_list("public_id", flat=True)) - set(
            readable.values_list("public_id", flat=True)
        )

    def for_requester(self, user: User) -> QuerySet[Ticket]:
        """Tickets `user` reported, form and chat, with when each last changed (BR-F3-04)."""
        return (
            self.filter(reporter=user)
            .select_related("workflow_status", "team", "reopened_from")
            .prefetch_related("sla_clocks", "ratings", "ticket_tags__tag")
            .annotate(
                last_update=Greatest(
                    "created_at",
                    Coalesce(Max("transfers__created_at"), "created_at"),
                    Coalesce(Max("comments__created_at"), "created_at"),
                )
            )
        )

    def in_view(
        self, view: StaffView, user: User, narrow: StaffFilter | None = None
    ) -> QuerySet[Ticket]:
        """The tickets `view` shows `user`, narrowed: lists of open work in urgency order, the rest
        newest first."""
        tickets = self.select_related(
            "reporter", "assigned_to", "workflow_status"
        ).prefetch_related("review_items", "sla_clocks", "ticket_tags__tag")
        tickets = tickets.filter(self.reach(user))
        match view:
            case StaffView.WORK:
                tickets = self.work_of(tickets, user)
            case StaffView.REVIEW:
                tickets = tickets.filter(models.Exists(self.waiting_reviews(user)))
            case StaffView.MINE:
                tickets = tickets.filter(assigned_to=user, resolved_at__isnull=True)
            case StaffView.OPEN:
                tickets = tickets.filter(resolved_at__isnull=True)
            case StaffView.RESOLVED:
                tickets = tickets.filter(resolved_at__isnull=False)
        if narrow is not None:
            tickets = self.narrowed(tickets, narrow)
        if view in (StaffView.RESOLVED, StaffView.ALL):
            return tickets.order_by("-created_at")
        return self.by_urgency(tickets, unowned_last=view == StaffView.WORK)

    def in_scope(
        self, scope: StaffScope, user: User, narrow: StaffFilter | None = None
    ) -> QuerySet[Ticket]:
        """The tickets `scope` shows `user`, open and finished, narrowed, security's holds only
        in its own tab or Everyone: open ones first in urgency order, then finished ones newest
        first."""
        tickets = self.select_related(
            "reporter", "assigned_to", "workflow_status"
        ).prefetch_related("review_items", "sla_clocks", "ticket_tags__tag")
        tickets = tickets.filter(self.reach(user)).filter(self.of_scope(scope, user))
        if scope.kind in (ScopeKind.MINE, ScopeKind.TEAM):
            tickets = self.unheld(tickets, user)
        if narrow is not None:
            tickets = self.narrowed(tickets, narrow)
        return self.by_urgency(tickets, unowned_last=False, finished_last=True)

    def of_scope(self, scope: StaffScope, user: User) -> models.Q:
        """The tickets `scope` holds for `user`, before their reach."""
        from apps.accounts.domain.access import department_subtrees
        from apps.review.models import ReviewItem

        match scope.kind:
            case ScopeKind.MINE:
                return models.Q(assigned_to=user)
            case ScopeKind.TEAM:
                team = next((t for t in self.teams_of(user) if t.slug == scope.team), None)
                if team is None:
                    return models.Q(pk__in=[])
                subtree = department_subtrees().get(team.pk, frozenset({team.pk}))
                return models.Q(team_id__in=subtree)
            case ScopeKind.SECURITY:
                if not self.may_open(scope, user):
                    return models.Q(pk__in=[])
                held = ReviewItem.objects.open_security().values("ticket_id")
                return models.Q(status=PipelineStatus.BLOCKED.value) | models.Q(pk__in=held)
            case ScopeKind.EVERYONE:
                return models.Q() if self.may_open(scope, user) else models.Q(pk__in=[])

    def may_open(self, scope: StaffScope, user: User) -> bool:
        """Whether `scope` is one of `user`'s tabs, whatever it holds."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        match scope.kind:
            case ScopeKind.MINE:
                return True
            case ScopeKind.TEAM:
                return any(team.slug == scope.team for team in self.teams_of(user))
            case ScopeKind.SECURITY:
                return Access.of(user).holds(Permission.SECURITY_QUEUE_WORK)
            case ScopeKind.EVERYONE:
                return Access.of(user).holds_everywhere(Permission.TICKETS_READ)

    def teams_of(self, user: User) -> list[Department]:
        """The teams `user` works in, heads or reads, the top of each subtree they read."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission

        read = Access.of(user).team_ids(Permission.TICKETS_READ)
        own = models.Q(head=user)
        if user.is_support_staff and user.department_id:
            own |= models.Q(pk=user.department_id)
        teams = Department.objects.live()
        if read is not None:
            top = models.Q(pk__in=read) & ~models.Q(parent_id__in=read)
            teams = teams.filter(own | top).filter(pk__in=read)
        else:
            teams = teams.filter(own)
        return list(teams.order_by("name"))

    def scope_tabs(self, user: User) -> list[ScopeTab]:
        """The tabs `user` may open, each with its ticket count: Mine always, the others only
        when they hold a ticket."""
        teams = self.teams_of(user)
        scopes = [StaffScope(ScopeKind.MINE)]
        scopes += [StaffScope(ScopeKind.TEAM, team.slug) for team in teams]
        scopes += [
            scope
            for scope in (StaffScope(ScopeKind.SECURITY), StaffScope(ScopeKind.EVERYONE))
            if self.may_open(scope, user)
        ]
        names = {team.slug: team.name for team in teams}
        labels = {ScopeKind.MINE: "Mine", ScopeKind.SECURITY: "Security holds"}
        labels[ScopeKind.EVERYONE] = "Everyone"
        tabs = []
        for scope in scopes:
            count = self.in_scope(scope, user).count()
            if count or scope.kind == ScopeKind.MINE:
                label = names[scope.team] if scope.team else labels[scope.kind]
                tabs.append(ScopeTab(scope.key, label, count))
        return tabs

    def waiting_reviews(self, user: User) -> QuerySet[ReviewItem]:
        """The open review items of an outer ticket, security's only for its members."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission
        from apps.review.models import SECURITY_QUEUES, ReviewItem

        waiting = ReviewItem.objects.filter(
            ticket=models.OuterRef("pk"), state__in=ReviewItem.OPEN_STATES
        )
        if not Access.of(user).holds(Permission.SECURITY_QUEUE_WORK):
            waiting = waiting.exclude(queue__in=SECURITY_QUEUES)
        return waiting

    def work_of(self, tickets: QuerySet[Ticket], user: User) -> QuerySet[Ticket]:
        """The open tickets on `user`'s desk."""
        return self.desk_of(tickets.filter(resolved_at__isnull=True), user)

    def desk_of(self, tickets: QuerySet[Ticket], user: User) -> QuerySet[Ticket]:
        """Tickets `user` owns, and those of their teams nobody owns; security's only for its
        members."""

        teams = [user.department_id] if user.is_support_staff and user.department_id else []
        tickets = tickets.filter(
            models.Q(assigned_to=user) | models.Q(assigned_to__isnull=True, team__in=teams)
        )
        return self.unheld(tickets, user)

    def security_hold(self) -> models.Q:
        """A ticket security holds: blocked, or with an open item in a security queue (F8)."""
        from apps.review.models import ReviewItem

        open_item = ReviewItem.objects.open_security().filter(ticket=models.OuterRef("pk"))
        return models.Q(status=PipelineStatus.BLOCKED.value) | models.Q(models.Exists(open_item))

    def unheld(self, tickets: QuerySet[Ticket], user: User) -> QuerySet[Ticket]:
        """`tickets` without security's holds, unless `user` works security's queue."""
        from apps.accounts.domain.access import Access
        from apps.accounts.domain.catalog import Permission
        from apps.review.models import ReviewItem

        if Access.of(user).holds(Permission.SECURITY_QUEUE_WORK):
            return tickets
        held = ReviewItem.objects.open_security().filter(
            ticket=models.OuterRef("pk"), comment__isnull=True
        )
        return tickets.exclude(status=PipelineStatus.BLOCKED.value).exclude(models.Exists(held))

    def narrowed(self, tickets: QuerySet[Ticket], narrow: StaffFilter) -> QuerySet[Ticket]:
        from apps.review.models import ReviewItem
        from apps.sla.models import Clock

        query = narrow.query.strip()
        if query:
            tickets = tickets.filter(
                models.Q(public_id__icontains=query) | models.Q(subject_masked__icontains=query)
            )
        if narrow.team:
            tickets = tickets.filter(team__slug=narrow.team)
        if narrow.owner:
            tickets = tickets.filter(assigned_to__username=narrow.owner)
        if narrow.priority:
            tickets = tickets.filter(priority=narrow.priority)
        if narrow.due_soon:
            warned = Clock.objects.open().filter(
                models.Q(breached_at__isnull=False) | models.Q(warned_at__isnull=False),
                ticket=models.OuterRef("pk"),
            )
            tickets = tickets.filter(models.Exists(warned))
        if narrow.step is None:
            return tickets
        in_review = models.Exists(
            ReviewItem.objects.filter(
                ticket=models.OuterRef("pk"), state__in=ReviewItem.OPEN_STATES
            )
        )
        tickets = tickets.filter(resolved_at__isnull=True)
        match narrow.step:
            case WorkStep.REVIEW:
                return tickets.filter(in_review)
            case WorkStep.WAITING:
                return tickets.exclude(in_review).filter(status=WAITING_ON_REQUESTER)
            case WorkStep.TAKE:
                return (
                    tickets.exclude(in_review)
                    .exclude(status=WAITING_ON_REQUESTER)
                    .filter(assigned_to__isnull=True)
                )
            case WorkStep.WORK:
                return (
                    tickets.exclude(in_review)
                    .exclude(status=WAITING_ON_REQUESTER)
                    .filter(assigned_to__isnull=False)
                )

    def by_urgency(
        self, tickets: QuerySet[Ticket], *, unowned_last: bool, finished_last: bool = False
    ) -> QuerySet[Ticket]:
        """Earliest running deadline first, then priority, then oldest; tickets waiting for the
        requester last, those with an owner before those without when `unowned_last`, and
        finished ones after every open one, newest first, when `finished_last`."""
        from apps.sla.models import Clock, ClockState

        counting = (
            Clock.objects.open()
            .filter(ticket=models.OuterRef("pk"))
            .order_by("-kind")
            .annotate(
                counts_to=models.Case(
                    models.When(state=ClockState.PAUSED.value, then=None),
                    default=F("due_at"),
                    output_field=models.DateTimeField(),
                )
            )
            .values("counts_to")[:1]
        )
        return tickets.annotate(
            unowned=models.Q(assigned_to__isnull=True),
            waits=models.Q(status=WAITING_ON_REQUESTER),
            counts_to=models.Subquery(counting),
        ).order_by(
            *([F("resolved_at").desc(nulls_first=True)] if finished_last else []),
            *(["unowned"] if unowned_last else []),
            "waits",
            F("counts_to").asc(nulls_last=True),
            F("priority").asc(nulls_last=True),
            "created_at",
        )

    def for_detail(self) -> QuerySet[Ticket]:
        """Tickets with what the staff detail shows loaded, each list in display order."""
        from apps.agent.models import AgentStep
        from apps.review.models import ReviewItem

        return self.select_related(
            "reporter",
            "assigned_to",
            "workflow_status",
            "customer",
            "incident",
            "agent_turn",
            "agent_turn__conversation",
        ).prefetch_related(
            models.Prefetch("routing_decisions", RoutingDecision.objects.order_by("-decided_at")),
            models.Prefetch("review_items", ReviewItem.objects.order_by("-created_at")),
            models.Prefetch("ai_runs", AiRun.objects.order_by("-created_at")),
            models.Prefetch(
                "ticket_tags",
                TicketTag.objects.select_related("tag").order_by(
                    "-is_primary", "-confidence", "created_at"
                ),
            ),
            models.Prefetch(
                "agent_turn__steps",
                AgentStep.objects.select_related("infra_query").order_by("seq"),
            ),
        )

    def board(
        self, user: User, *, scope: StaffScope, narrow: StaffFilter, per_column: int
    ) -> TicketBoard:
        """The newest `per_column` tickets of each column that `scope` shows `user`, narrowed,
        and every column's count."""
        from apps.review.models import ReviewItem

        shown = self.in_scope(scope, user, narrow)
        waiting = ReviewItem.objects.filter(
            ticket=models.OuterRef("pk"),
            state__in=ReviewItem.OPEN_STATES,
            comment__isnull=True,
        )
        unscreened = (PipelineStatus.NEW.value, PipelineStatus.BLOCKED.value)
        tickets = self.filter(pk__in=shown.order_by().values("pk")).annotate(
            column=models.Case(
                models.When(
                    resolved_at__isnull=False, status=CLOSED, then=models.Value(BoardColumn.CLOSED)
                ),
                models.When(resolved_at__isnull=False, then=models.Value(BoardColumn.RESOLVED)),
                models.When(status__in=unscreened, then=models.Value(BoardColumn.REVIEW)),
                models.When(models.Exists(waiting), then=models.Value(BoardColumn.REVIEW)),
                models.When(accepted_at__isnull=True, then=models.Value(BoardColumn.TO_CLAIM)),
                default=models.Value(BoardColumn.IN_PROGRESS),
                output_field=models.CharField(),
            )
        )
        counts = dict(tickets.values_list("column").annotate(n=models.Count("id")).order_by())
        newest = (
            tickets.annotate(
                rank=Window(RowNumber(), partition_by=F("column"), order_by=F("created_at").desc())
            )
            .filter(rank__lte=per_column)
            .select_related("reporter", "assigned_to", "workflow_status")
            .prefetch_related("review_items", "sla_clocks", "ticket_tags__tag")
            .order_by("-created_at")
        )
        return TicketBoard(items=list(newest), counts=counts)

    def page(
        self,
        view: StaffView,
        user: User,
        *,
        narrow: StaffFilter,
        number: int,
        size: int,
        scope: StaffScope | None = None,
    ) -> TicketPage:
        """One page of `scope`, else of `view`, with the size of every view for the sidebar."""
        tickets = (
            self.in_view(view, user, narrow)
            if scope is None
            else self.in_scope(scope, user, narrow)
        )
        start = (number - 1) * size
        return TicketPage(
            items=list(tickets[start : start + size]),
            total=tickets.count(),
            counts=self.view_counts(user),
        )

    def dated(self, tickets: QuerySet[Ticket]) -> QuerySet[Ticket]:
        """The tickets with what `LATE` and `WARNED` read."""
        from apps.sla.models import Clock

        clocks = Clock.objects.open().filter(ticket=models.OuterRef("pk"))
        return tickets.annotate(
            is_late=models.Exists(clocks.filter(breached_at__isnull=False)),
            is_warned=models.Exists(clocks.filter(warned_at__isnull=False)),
        )

    def summary(
        self, view: StaffView, user: User, narrow: StaffFilter, scope: StaffScope | None = None
    ) -> TicketSummary:
        """The figures of the tickets `scope`, else `view`, shows `user`, narrowed, and what they
        show."""
        th = settings.THRESHOLDS.reports
        shown = (
            self.in_view(view, user, narrow)
            if scope is None
            else self.in_scope(scope, user, narrow)
        )
        tickets = self.filter(pk__in=shown.order_by().values("pk"))
        dated = self.dated(tickets)

        def shares(key: str, name: str) -> list[Share]:
            rows = dated.values_list(key, name).annotate(
                n=models.Count("pk", distinct=True),
                n_late=models.Count("pk", distinct=True, filter=LATE),
                n_soon=models.Count("pk", distinct=True, filter=WARNED),
            )
            return [Share(k or "", label or "", *n) for k, label, *n in rows.order_by("-n", key)]

        now = timezone.now()
        edges = [None, *(now - timedelta(days=d) for d in th.insight_age_days), None]

        def ages(step: WorkStep) -> AgeRow:
            buckets = {}
            for i, (newest, oldest) in enumerate(zip(edges, edges[1:], strict=False)):
                within = models.Q()
                if newest is not None:
                    within &= models.Q(created_at__lte=newest)
                if oldest is not None:
                    within &= models.Q(created_at__gt=oldest)
                buckets[f"b{i}"] = models.Count("pk", filter=within)
            row = self.narrowed(tickets, StaffFilter(step=step)).aggregate(**buckets)
            return AgeRow(step.value, [row[name] for name in buckets])

        at_risk = StaffFilter(step=WorkStep.TAKE, due_soon=True)
        figures = TicketSummary(
            total=tickets.count(),
            due_soon=self.narrowed(tickets, StaffFilter(due_soon=True)).count(),
            late=dated.filter(LATE).count(),
            at_risk_unowned=self.narrowed(tickets, at_risk).count(),
            by_step={
                step.value: self.narrowed(tickets, StaffFilter(step=step)).count()
                for step in WorkStep
            },
            by_status=shares("status", "workflow_status__name"),
            by_priority=shares("priority", "priority"),
            by_team=shares("team__slug", "team__name"),
            by_owner=shares("assigned_to__username", "assigned_to__username"),
            by_category=shares("category", "category"),
            age_bounds=list(th.insight_age_days),
            ages=[ages(step) for step in WorkStep],
            flow=self.flow(view, user, narrow, th.insight_flow_days, scope),
        )
        return replace(figures, findings=findings_of(figures, th))

    def flow(
        self,
        view: StaffView,
        user: User,
        narrow: StaffFilter,
        days: int,
        scope: StaffScope | None = None,
    ) -> list[FlowDay]:
        """The last `days` days of the tickets `scope`, else `view`, would show `user`, open or
        not; empty when `view` or `narrow` holds only open tickets in one state."""
        if narrow.step or narrow.due_soon:
            return []
        tickets = self.filter(self.reach(user))
        if scope is not None:
            return self.daily_flow(self.in_scope(scope, user, narrow), days)
        if view in (StaffView.REVIEW, StaffView.RESOLVED):
            return []
        match view:
            case StaffView.WORK:
                tickets = self.desk_of(tickets, user)
            case StaffView.MINE:
                tickets = tickets.filter(assigned_to=user)
        return self.daily_flow(self.narrowed(tickets, narrow), days)

    def daily_flow(self, tickets: QuerySet[Ticket], days: int) -> list[FlowDay]:
        """How many of `tickets` were opened, finished and left open on each of the last `days`."""
        tickets = self.filter(pk__in=tickets.order_by().values("pk"))
        today = timezone.localdate()
        first = today - timedelta(days=days - 1)

        def per_day(when: str) -> dict[date, int]:
            rows = tickets.filter(**{f"{when}__date__gte": first}).values_list(TruncDate(when))
            return dict(rows.annotate(n=models.Count("pk")).order_by())

        opened, finished = per_day("created_at"), per_day("resolved_at")
        still_open = (
            tickets.filter(created_at__date__lt=first)
            .filter(models.Q(resolved_at__isnull=True) | models.Q(resolved_at__date__gte=first))
            .count()
        )
        flow = []
        for n in range(days):
            day = first + timedelta(days=n)
            came, went = opened.get(day, 0), finished.get(day, 0)
            still_open += came - went
            flow.append(FlowDay(day, came, went, still_open))
        return flow

    def view_counts(self, user: User) -> dict[str, int]:
        """How many tickets each staff view holds for `user`."""
        return {view.value: self.in_view(view, user).count() for view in StaffView}

    def next_public_id(self) -> str:
        # Backed by a dedicated Postgres sequence (apps/tickets/migrations/
        # 0002_sequences_and_sql.py), not a row count, so IDs stay monotonic and
        # collision-free under concurrent submission.
        with connection.cursor() as cur:
            cur.execute("SELECT nextval('ticket_public_id_seq')")
            n = cast(tuple[int], cur.fetchone())[0]
        return f"TKT-{timezone.now().year}-{n:06d}"

    def similar_to(
        self, embedding: list[float], category: str | None, threshold: float, window: timedelta
    ) -> list[Ticket]:
        since = timezone.now() - window
        qs = (
            self.filter(created_at__gte=since)
            .exclude(embedding_row__isnull=True)
            .annotate(distance=CosineDistance("embedding_row__embedding", embedding))
            .filter(distance__lte=1 - threshold)
            .order_by("distance")
        )
        if category:
            qs = qs.filter(
                models.Q(category=category) | models.Q(ticket_tags__tag__slug=category)
            ).distinct()
        return list(qs)

    def resolved_near(
        self, near: TicketEmbedding, since: datetime, floor: float
    ) -> QuerySet[Ticket]:
        """Tickets resolved since `since` whose embedding, from `near`'s model, is at least `floor`
        similar to `near`, nearest first, with `similarity` annotated."""
        distance = CosineDistance("embedding_row__embedding", near.embedding)
        return (
            self.filter(resolved_at__gte=since, embedding_row__model=near.model)
            .exclude(pk=near.ticket_id)
            .annotate(similarity=1 - distance)
            .filter(similarity__gte=floor)
            .order_by("-similarity", "-resolved_at")
        )

    def rolling_baseline(
        self, category: str | None, days: int = 30, window_minutes: int = 15
    ) -> tuple[float, float]:
        """Mean and stddev of ticket count per `window_minutes` bucket, over
        the trailing `days` window, for the given category. Returns (mean,
        std). With too little history, falls back to a conservative (0, 0) so
        the 3-sigma check simply requires `min_count` to trigger — better to
        lean toward escalation early than to silently need a month of data
        before mass-incident detection works at all."""

        since = timezone.now() - timedelta(days=days)
        qs = self.filter(created_at__gte=since)
        if category:
            qs = qs.filter(
                models.Q(category=category) | models.Q(ticket_tags__tag__slug=category)
            ).distinct()

        total_minutes = days * 24 * 60
        n_buckets = max(1, total_minutes // window_minutes)
        total_count = qs.count()
        if total_count == 0:
            return 0.0, 0.0

        mean = total_count / n_buckets
        # Poisson-ish approximation for std when we don't have per-bucket
        # counts cheaply available; adequate for an adaptive floor, not meant
        # to be a precise statistical model.
        std = mean**0.5
        return mean, std


class Ticket(BaseModel):
    """§3.1. The main table holds ONLY masked data — raw PII never lands
    here (see PiiQuarantine below and apps/tickets/domain/masking.py)."""

    public_id = models.CharField(max_length=32, unique=True)  # TKT-2026-000123
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="reported_tickets"
    )
    # The reporter's department when they submitted (FR-F14-014).
    requester_department = models.ForeignKey(
        "accounts.Department", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    subject_masked = models.TextField()
    body_masked = models.TextField()
    pii_level = models.CharField(max_length=20, choices=[(p.value, p.value) for p in PIILevel])
    pii_map = models.JSONField(default=dict)  # {"[EMAIL_1]": "<quarantine ref uuid>"}

    status = models.CharField(max_length=20, default="new")
    source = models.CharField(
        max_length=10,
        choices=[(s.value, s.value) for s in TicketSource],
        default=TicketSource.FORM.value,
    )
    # Set by router.py, a person's recorded reroute or a reviewer's confirmation of Jev's choice,
    # never from a proposal (ADR-0001, BR-F2-06).
    category = models.CharField(max_length=20, null=True, blank=True)
    # The team's slug, kept equal to `team` for existing readers (FR-F2-013).
    assigned_team = models.CharField(max_length=50, null=True, blank=True)
    team = models.ForeignKey(
        "accounts.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tickets",
    )
    # When its owner accepted it; None while it waits for them.
    accepted_at = models.DateTimeField(null=True, blank=True)

    incident = models.ForeignKey(
        Incident, on_delete=models.SET_NULL, null=True, blank=True, related_name="tickets"
    )
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="duplicates"
    )
    # The chat conversation the question was asked in (F3); None for form tickets.
    conversation = models.ForeignKey(
        "chat.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tickets",
    )
    # The completed ticket this one was submitted to reopen, after its window (BR-F3-08).
    reopened_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="reopened_as"
    )

    # Mirror of the resolution clock's due time (F1); `before_sla` rules read it.
    sla_due_at = models.DateTimeField(null=True, blank=True)
    priority = models.CharField(
        max_length=2, null=True, blank=True, choices=[(p, p) for p in ("P1", "P2", "P3", "P4")]
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    reopened_count = models.SmallIntegerField(default=0)  # the most important metric
    # How many times the ticket has entered a completed status; ratings are per value (BR-F3-10).
    resolution_seq = models.SmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    # The lifecycle's position (ADR-0028); `status` holds this status's key.
    workflow_status = models.ForeignKey(
        "lifecycle.WorkflowStatus",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
    )
    waiting_transform = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    # The agent turn that opened this ticket (F15).
    agent_turn = models.ForeignKey(
        "agent.AgentTurn", on_delete=models.SET_NULL, null=True, blank=True, related_name="tickets"
    )
    # Why the agent handed this ticket to a person (F15); the router's gate reads it.
    agent_handoff_reason = models.CharField(
        max_length=40,
        null=True,
        blank=True,
        choices=[(r.value, r.value) for r in sorted(AGENT_HANDOFF_REASONS)],
    )
    # The agent's summary of what an `agent_needs_staff` ticket asks for, shown to staff only
    # (F15 BR-F15-25).
    proposed_handoff_summary = models.TextField(null=True, blank=True)
    # The reporter's customer company, read from Keystone when the pipeline starts (F17 BR-F17-21).
    customer = models.ForeignKey(
        "infra.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="tickets"
    )
    customer_lookup = models.CharField(
        max_length=12, null=True, blank=True, choices=[(c.value, c.value) for c in CustomerLookup]
    )

    class Meta(BaseModel.Meta):
        db_table = "tickets"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(agent_handoff_reason__isnull=True)
                | models.Q(
                    agent_handoff_reason__in=[r.value for r in sorted(AGENT_HANDOFF_REASONS)]
                ),
                name="tickets_agent_handoff_reason_known",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    customer__isnull=False,
                    customer_lookup__isnull=False,
                    customer_lookup=CustomerLookup.FOUND.value,
                )
                | models.Q(
                    models.Q(customer_lookup__isnull=True)
                    | models.Q(
                        customer_lookup__in=[
                            CustomerLookup.NONE.value,
                            CustomerLookup.UNAVAILABLE.value,
                        ]
                    ),
                    customer__isnull=True,
                ),
                name="tickets_customer_matches_lookup",
            ),
        ]

    objects = TicketManager()

    def __str__(self) -> str:
        return self.public_id

    def open_review(self) -> ReviewItem | None:
        """Its review item still waiting for a person, most urgent first; a held comment's is
        decided from the comment, and a runbook's is advice for the resolver (ADR-0072)."""
        waiting = [
            r
            for r in self.review_items.all()
            if r.is_open and r.comment_id is None and r.queue != ReviewQueue.RUNBOOK_APPROVAL.value
        ]
        return min(waiting, key=lambda r: (r.priority, r.created_at), default=None)

    def stage(self) -> Stage:
        """What a person does with it now: review it, work on it, or resolve it."""
        if self.resolved_at is not None:
            return Stage.RESOLVE
        if self.status == PipelineStatus.NEW.value or self.open_review() is not None:
            return Stage.REVIEW
        return Stage.WORK

    def is_held_by_security(self) -> bool:
        """Whether security holds the ticket: blocked, or with an open item in a security queue
        (F8, `TicketManager.security_hold`)."""
        from apps.review.models import ReviewItem

        return (
            self.status == PipelineStatus.BLOCKED.value
            or ReviewItem.objects.open_security().filter(ticket=self).exists()
        )

    def has_unsafe_text(self) -> bool:
        """Whether its text is unscreened or judged unsafe: still in triage, its masking failed or
        found critical PII, or the agent handed it off for injection (BR-F17-06, BR-F18-02)."""
        return (
            self.status == PipelineStatus.NEW.value
            or self.pii_level in _WITHHELD_PII
            or self.agent_handoff_reason == ReasonCode.AGENT_INJECTION_DETECTED.value
        )

    def enter_status(self, status: WorkflowStatus) -> None:
        """Puts the ticket in `status` and saves the fields that changed."""
        self.workflow_status = status
        self.status = status.key
        self.version += 1
        if not status.is_completed:
            self.resolved_at = None
        elif self.resolved_at is None:
            self.resolved_at = timezone.now()
            self.resolution_seq += 1
        self.save(
            update_fields=["workflow_status", "status", "version", "resolved_at", "resolution_seq"]
        )

    def store_embedding(self, embedding: list[float], model_name: str) -> TicketEmbedding:
        return TicketEmbedding.objects.update_or_create(
            ticket=self, defaults={"model": model_name, "embedding": embedding}
        )[0]

    @property
    def tag_slugs(self) -> list[str]:
        """Ordered tag slugs attached to this ticket (`tags[0]` is primary)."""
        prefetched = getattr(self, "_prefetched_objects_cache", {}).get("ticket_tags")
        if prefetched is not None:
            rows = sorted(
                prefetched,
                key=lambda r: (
                    not r.is_primary,
                    -(r.confidence if r.confidence is not None else -1.0),
                    r.created_at,
                ),
            )
            slugs = [r.tag.slug for r in rows]
        else:
            slugs = list(
                self.ticket_tags.select_related("tag")
                .order_by("-is_primary", "-confidence", "created_at")
                .values_list("tag__slug", flat=True)
            )
        if slugs:
            return slugs
        return [self.category] if self.category else []

    @property
    def primary_tag(self) -> str | None:
        """The primary tag slug determining ownership and SLA."""
        slugs = self.tag_slugs
        return slugs[0] if slugs else self.category

    def set_tags(
        self,
        tags: Sequence[tuple[str, float | None]] | Sequence[str],
        *,
        source: str = "ai",
        max_tags: int = 3,
    ) -> list[str]:
        """Atomically replace attached `TicketTag` rows and sync legacy `Ticket.category`."""
        from django.db import transaction
        from apps.categories.models import Tag

        normalized: list[tuple[str, float | None]] = []
        seen: set[str] = set()
        for entry in tags:
            if isinstance(entry, str):
                slug, conf = entry, None
            else:
                slug, conf = entry
            slug = (slug or "").strip()
            if not slug or slug in seen:
                continue
            seen.add(slug)
            normalized.append((slug, conf))
            if len(normalized) >= max_tags:
                break

        with transaction.atomic():
            TicketTag.objects.filter(ticket=self).delete()
            if normalized:
                tag_map = {
                    t.slug: t for t in Tag.objects.filter(slug__in=[s for s, _ in normalized])
                }
                rows_to_create: list[TicketTag] = []
                for idx, (slug, conf) in enumerate(normalized):
                    tag_obj = tag_map.get(slug)
                    if tag_obj is None:
                        continue
                    rows_to_create.append(
                        TicketTag(
                            ticket=self,
                            tag=tag_obj,
                            is_primary=(idx == 0),
                            confidence=conf,
                            source=source,
                        )
                    )
                if rows_to_create:
                    TicketTag.objects.bulk_create(rows_to_create)
            primary = normalized[0][0] if normalized else None
            if self.category != primary:
                self.category = primary
                self.save(update_fields=["category"])

        # Clear prefetch cache so subsequent reads reflect the new rows.
        cache = getattr(self, "_prefetched_objects_cache", None)
        if isinstance(cache, dict):
            cache.pop("ticket_tags", None)
        return [s for s, _ in normalized]


class TicketTag(BaseModel):
    """Join table for multi-label tags on a ticket; index 0 (`is_primary=True`) owns routing & SLA."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="ticket_tags")
    tag = models.ForeignKey(
        "categories.Category", on_delete=models.PROTECT, related_name="ticket_tags"
    )
    is_primary = models.BooleanField(default=False)
    confidence = models.FloatField(null=True, blank=True)
    source = models.CharField(max_length=20, default="ai")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "ticket_tags"
        ordering = ["-is_primary", "-confidence", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["ticket", "tag"], name="uq_ticket_tags_ticket_tag"),
            models.UniqueConstraint(
                fields=["ticket"],
                condition=models.Q(is_primary=True),
                name="uq_ticket_tags_one_primary",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ticket.public_id}:{self.tag.slug}"


class TicketEmbedding(models.Model):
    """Split from `tickets` so re-embedding on a model change never locks
    the main table (spec §3.1 comment)."""

    ticket = models.OneToOneField(
        Ticket, on_delete=models.CASCADE, primary_key=True, related_name="embedding_row"
    )
    model = models.CharField(max_length=100)
    embedding = VectorField(dimensions=1024)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ticket_embeddings"


class PiiQuarantineManager(models.Manager["PiiQuarantine"]):
    def store(self, ticket: Ticket, entries: dict[str, QuarantineEntry]) -> None:
        """One encrypted row per placeholder, from `build_quarantine_entries`."""
        self.bulk_create(
            [
                PiiQuarantine(
                    ref=entry.ref,
                    ticket=ticket,
                    ciphertext=entry.ciphertext,
                    nonce=entry.nonce,
                    expires_at=entry.expires_at,
                    value_hash=entry.value_hash,
                )
                for entry in entries.values()
            ]
        )

    def store_for_turn(self, turn: AgentTurn, entries: dict[str, QuarantineEntry]) -> None:
        """One encrypted row per placeholder of an agent turn's message (F15)."""
        self.bulk_create(
            [
                PiiQuarantine(
                    ref=entry.ref,
                    agent_turn=turn,
                    ciphertext=entry.ciphertext,
                    nonce=entry.nonce,
                    expires_at=entry.expires_at,
                )
                for entry in entries.values()
            ]
        )

    def copy_to(self, ticket: Ticket, pii_map: dict[str, str], text: str) -> dict[str, str]:
        """Copies the entries `pii_map` names for each placeholder in `text` to `ticket`; the
        ticket's placeholders and their new refs (BR-F15-18)."""
        wanted = {ph: ref for ph, ref in pii_map.items() if ph in text}
        rows = {str(row.ref): row for row in self.filter(ref__in=list(wanted.values()))}
        copies = {
            ph: PiiQuarantine(
                ref=uuid.uuid4(),
                ticket=ticket,
                ciphertext=rows[ref].ciphertext,
                nonce=rows[ref].nonce,
                expires_at=rows[ref].expires_at,
            )
            for ph, ref in wanted.items()
            if ref in rows
        }
        self.bulk_create(copies.values())
        return {ph: str(row.ref) for ph, row in copies.items()}


class PiiQuarantine(models.Model):
    """§3.1. Raw PII, encrypted at the application layer (AES-GCM, key
    outside the DB — see utils/crypto.py), with a hard TTL."""

    ref = models.UUIDField(primary_key=True, editable=False)
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, null=True, related_name="quarantine_entries"
    )
    # The agent turn whose message held the value (F15); a row has one owner.
    agent_turn = models.ForeignKey(
        "agent.AgentTurn", on_delete=models.CASCADE, null=True, related_name="quarantine_entries"
    )
    ciphertext = models.BinaryField()
    nonce = models.BinaryField()
    # Custom field values only; empty on every other row.
    value_hash = models.CharField(max_length=64, blank=True, default="")
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "pii_quarantine"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ticket__isnull=False, agent_turn__isnull=True)
                | models.Q(ticket__isnull=True, agent_turn__isnull=False),
                name="pii_quarantine_one_owner",
            )
        ]

    objects = PiiQuarantineManager()


class PiiAccessLogQuerySet(models.QuerySet["PiiAccessLog"]):
    def matching(
        self,
        *,
        ticket: str | None = None,
        actor: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        reason_code: RevealReason | None = None,
    ) -> PiiAccessLogQuerySet:
        """Rows for a ticket's public id, an actor's username, a time range and a reason."""
        rows = self.select_related("actor", "ticket")
        if ticket:
            rows = rows.filter(ticket__public_id=ticket)
        if actor:
            rows = rows.filter(actor__username=actor)
        if since:
            rows = rows.filter(accessed_at__gte=since)
        if until:
            rows = rows.filter(accessed_at__lt=until)
        if reason_code:
            rows = rows.filter(reason_code=reason_code.value)
        return rows.order_by("-accessed_at")

    def by_actor_since(self, actor: User, since: datetime) -> PiiAccessLogQuerySet:
        """The actor's reveals since a time."""
        return self.filter(actor=actor, accessed_at__gte=since)


class PiiAccessLog(BaseModel):
    """One row per raw-PII value returned to a person (spec §3.1, F5)."""

    ref = models.UUIDField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="pii_reveals")
    placeholder = models.CharField(max_length=40)
    reason_code = models.CharField(
        max_length=30, choices=[(r.value, r.value) for r in RevealReason]
    )
    reason = models.TextField()  # masked by the regex tier
    review_item = models.ForeignKey(
        "review.ReviewItem", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    outcome = models.CharField(max_length=20, default="revealed")
    accessed_at = models.DateTimeField(auto_now_add=True)

    objects = PiiAccessLogQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "pii_access_log"


class AiRunManager(models.Manager["AiRun"]):
    def cost_today_usd(self) -> float:
        """Total AI spend since 00:00 UTC — what `budget.daily_cost_ceiling_usd`
        is compared against."""
        today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        total = self.filter(created_at__gte=today_start).values_list("cost_usd", flat=True)
        return float(sum(c or 0 for c in total))


class AiRun(BaseModel):
    """§3.3. One ai-engine run of a ticket: its proposal and the signals the router reads."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="ai_runs")
    idempotency_key = models.CharField(max_length=100, unique=True)  # ticket_id + attempt

    prompt_version = models.CharField(max_length=50)
    model = models.CharField(max_length=100)
    graph_version = models.CharField(max_length=50)

    proposed_draft = models.JSONField(null=True, blank=True)

    trust_signals = models.JSONField()

    retrieved_chunks = models.JSONField(default=list)
    tokens_in = models.IntegerField(null=True, blank=True)
    tokens_out = models.IntegerField(null=True, blank=True)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    latency_ms = models.IntegerField(null=True, blank=True)
    degraded_reason = models.CharField(max_length=100, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "ai_runs"

    objects = AiRunManager()


def _held_back_q() -> models.Q:
    """Decisions whose branch has a flag that wasn't on in their snapshot (ADR-0051)."""
    return reduce(
        or_,
        (
            models.Q(branch=branch)
            & ~models.Q(rollout_snapshot__contains={flag.value: FlagState.ON.value})
            for branch, flag in BRANCH_FLAG.items()
        ),
    )


class RoutingDecisionQuerySet(models.QuerySet["RoutingDecision"]):
    def held_back(self) -> RoutingDecisionQuerySet:
        """Decisions a person handled because their branch's flag was off (ADR-0051)."""
        return self.filter(_held_back_q())

    def carried_out(self) -> RoutingDecisionQuerySet:
        """Decisions whose branch has no flag, or whose flag was on."""
        return self.exclude(_held_back_q())


class RoutingDecision(BaseModel):
    """§3.3. `thresholds_used` is a snapshot, not a reference — three
    months from now, "what were the thresholds at the time" must be
    answerable without knowing when thresholds.yaml last changed."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="routing_decisions")
    ai_run = models.ForeignKey(
        AiRun, on_delete=models.SET_NULL, null=True, blank=True, related_name="routing_decisions"
    )

    branch = models.CharField(max_length=20)
    reason_code = models.CharField(max_length=50)
    reason_detail = models.TextField()
    gate_failed = models.CharField(max_length=100, null=True, blank=True)
    thresholds_used = models.JSONField()
    # Each active category's slug, version and flags when the decision ran (ADR-0049).
    categories_used = models.JSONField(default=list, blank=True)
    # The flags and thresholds version the decision ran under (F9, BR-F9-09).
    rollout_snapshot = models.JSONField(default=dict, blank=True)
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "routing_decisions"

    objects = RoutingDecisionQuerySet.as_manager()

    def was_held_back(self) -> bool:
        """Whether its branch has a flag that wasn't on in its snapshot (ADR-0051)."""
        flag = BRANCH_FLAG.get(self.branch)
        return flag is not None and self.rollout_snapshot.get(flag.value) != FlagState.ON.value

    def handed_off_as(self) -> str:
        """The branch its ticket took to people: `hitl` for an automatic route or reply that was
        held back, else its own (ADR-0055)."""
        automatic = self.branch == Branch.AUTO_ROUTE.value
        return Branch.HITL.value if automatic and self.was_held_back() else self.branch


class CommentAuthorKind(StrEnum):
    REQUESTER = "requester"
    STAFF = "staff"
    SYSTEM = "system"


class CommentVisibility(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"


class TicketCommentQuerySet(models.QuerySet["TicketComment"]):
    def public(self) -> TicketCommentQuerySet:
        return self.filter(visibility=CommentVisibility.PUBLIC.value)

    def for_staff(self) -> TicketCommentQuerySet:
        """Comments staff may read: none still held for a masking review (UC-F3-03 3y)."""
        return self.filter(hidden_for_review=False)


class TicketComment(BaseModel):
    """A public comment or an internal note on a ticket, masked before it was stored (BR-F3-06)."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ticket_comments",
    )
    author_kind = models.CharField(
        max_length=10, choices=[(k.value, k.value) for k in CommentAuthorKind]
    )
    visibility = models.CharField(
        max_length=10, choices=[(v.value, v.value) for v in CommentVisibility]
    )
    body_masked = models.TextField()
    pii_level = models.CharField(max_length=20, choices=[(p.value, p.value) for p in PIILevel])
    # Masking failed: staff don't see it until a reviewer shows it.
    hidden_for_review = models.BooleanField(default=False)
    # A reviewer discarded it; it stays hidden and the requester is asked to resend.
    discarded_at = models.DateTimeField(null=True, blank=True)
    # The incident broadcast a system comment carries (F7).
    broadcast = models.ForeignKey(
        "incidents.IncidentBroadcast",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TicketCommentQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "ticket_comments"
        indexes = [models.Index(fields=["ticket", "created_at"], name="ticket_comments_thread")]


class TicketRating(BaseModel):
    """The requester's 1–5 rating of one resolution of a ticket (BR-F3-10)."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="ratings")
    resolution_seq = models.SmallIntegerField()
    score = models.SmallIntegerField()
    comment_masked = models.TextField(null=True, blank=True)
    rated_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(BaseModel.Meta):
        db_table = "ticket_ratings"
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "resolution_seq"], name="ticket_ratings_one_per_resolution"
            ),
            models.CheckConstraint(
                condition=models.Q(score__gte=1, score__lte=5), name="ticket_ratings_score_1_5"
            ),
        ]


class TicketSimilarUseQuerySet(models.QuerySet["TicketSimilarUse"]):
    def pressed_by(self, ticket: Ticket, person: User) -> set[uuid.UUID]:
        """The source tickets `person` marked as helping with `ticket`."""
        return set(self.filter(ticket=ticket, person=person).values_list("source_id", flat=True))


class TicketSimilarUse(BaseModel):
    """A person's mark that a similar resolved ticket helped with a ticket (F20, ADR-0076)."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="similar_uses")
    source = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="+")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    similarity = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TicketSimilarUseQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "ticket_similar_uses"
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "source", "person"], name="ticket_similar_uses_one_per_person"
            ),
        ]


class BriefState(StrEnum):
    OK = "ok"
    FAILED = "failed"


class TicketBriefQuerySet(models.QuerySet["TicketBrief"]):
    def current_for(self, ticket: Ticket) -> TicketBrief | None:
        """The ticket's latest brief that was written."""
        return self.filter(ticket=ticket, state=BriefState.OK.value).order_by("-created_at").first()

    def latest_for(self, ticket: Ticket) -> TicketBrief | None:
        """The ticket's latest brief, written or failed."""
        return self.filter(ticket=ticket).order_by("-created_at").first()


class TicketBrief(BaseModel):
    """A catch-up brief a person asked for on a ticket, or the failure to write one (F21,
    ADR-0077)."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="briefs")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    state = models.CharField(max_length=10, choices=[(s.value, s.value) for s in BriefState])
    failure_code = models.CharField(max_length=40, blank=True, default="")
    through_ref = models.CharField(max_length=60)
    item_count = models.PositiveIntegerField(default=0)
    truncated = models.BooleanField(default=False)
    withheld_count = models.PositiveIntegerField(default=0)
    proposed_happened = models.JSONField(default=list)
    proposed_tried = models.JSONField(default=list)
    proposed_waiting = models.JSONField(default=list)
    dropped_line_count = models.PositiveIntegerField(default=0)
    prompt_version = models.CharField(max_length=60, blank=True, default="")
    model = models.CharField(max_length=120, blank=True, default="")
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TicketBriefQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "ticket_briefs"
        indexes = [models.Index(fields=["ticket", "-created_at"], name="ticket_briefs_latest")]

    def covers(self, through_ref: str) -> bool:
        """Whether this brief was written and saw the record through `through_ref`."""
        return self.state == BriefState.OK.value and self.through_ref == through_ref


class TicketBriefFeedback(BaseModel):
    """A person's mark that a catch-up brief was accurate or wrong (F21)."""

    brief = models.ForeignKey(TicketBrief, on_delete=models.CASCADE, related_name="feedback")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    accurate = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "ticket_brief_feedback"
        constraints = [
            models.UniqueConstraint(fields=["brief", "person"], name="ticket_brief_feedback_one"),
        ]


class ReplyDraftState(StrEnum):
    READY = "ready"
    FAILED = "failed"


class ReplyDraftTarget(StrEnum):
    """Which box a draft fills: the public reply, or the message that goes with resolving."""

    REPLY = "reply"
    RESOLVE = "resolve"


class TicketReplyDraftQuerySet(models.QuerySet["TicketReplyDraft"]):
    def written_since(self, ticket: Ticket, person: User, since: datetime) -> int:
        """How many drafts `person` asked for on `ticket` since `since`."""
        return self.filter(ticket=ticket, requested_by=person, created_at__gte=since).count()

    def linkable(
        self, draft_id: uuid.UUID, ticket: Ticket, person: User, since: datetime
    ) -> TicketReplyDraft | None:
        """The draft a comment by `person` on `ticket` may link to: ready, unsent, written by
        them on this ticket since `since`; else None."""
        return (
            self.select_for_update()
            .filter(
                id=draft_id,
                ticket=ticket,
                requested_by=person,
                state=ReplyDraftState.READY.value,
                sent_comment__isnull=True,
                created_at__gte=since,
            )
            .first()
        )


class TicketReplyDraft(BaseModel):
    """A reply draft a person asked for on a ticket, or the failure to write one (F22, ADR-0078)."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="reply_drafts")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    target = models.CharField(max_length=10, choices=[(t.value, t.value) for t in ReplyDraftTarget])
    sources = models.JSONField(default=list)
    state = models.CharField(max_length=10, choices=[(s.value, s.value) for s in ReplyDraftState])
    failure_code = models.CharField(max_length=40, blank=True, default="")
    item_count = models.PositiveIntegerField(default=0)
    truncated = models.BooleanField(default=False)
    withheld_count = models.PositiveIntegerField(default=0)
    proposed_statements = models.JSONField(default=list)
    proposed_questions = models.JSONField(default=list)
    dropped_count = models.PositiveIntegerField(default=0)
    offered_text = models.TextField(blank=True, default="")
    prompt_version = models.CharField(max_length=60, blank=True, default="")
    model = models.CharField(max_length=120, blank=True, default="")
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    sent_comment = models.OneToOneField(
        TicketComment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reply_draft",
    )
    edit_distance = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TicketReplyDraftQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "ticket_reply_drafts"
        indexes = [
            models.Index(fields=["ticket", "requested_by", "-created_at"], name="reply_drafts_mine")
        ]
