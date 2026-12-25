"""One row per read of the cloud or its observability: who asked, through what, what was
sent and how it ended (F17, ADR-0048 §9); the customer companies, each a Keystone domain
with a tier (F17 §o, ADR-0048 decision 11); a ticket's cue runs, the resources each
linked and the cues each collected (F17 §o.8, ADR-0048 decision 10); and the resources a
person picked from a choice card in the chat (F17 BR-F17-26); and the requests a person filed
from the cloud console's Help Box (ADR-0069)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Self

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models

from apps.core.models import BaseModel
from apps.infra.domain.vocabulary import (
    CueChange,
    CueRunOutcome,
    CueStatus,
    HelpProblem,
    ResourceKind,
    ResourceSource,
)
from apps.lifecycle.domain.vocabulary import StatusKind
from apps.lifecycle.models import Transfer

if TYPE_CHECKING:
    from apps.tickets.models import Ticket


def _choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


class InfraVia(StrEnum):
    HUMAN = "human"
    AGENT = "agent"
    CUE = "cue"


class InfraBackend(StrEnum):
    PROMETHEUS = "prometheus"
    ELASTICSEARCH = "elasticsearch"
    ALERTMANAGER = "alertmanager"
    CLOUD = "cloud"


class InfraQueryKind(StrEnum):
    STRUCTURED = "structured"
    PROMQL = "promql"
    RESOURCE = "resource"


class InfraOutcome(StrEnum):
    OK = "ok"
    REFUSED = "refused"
    BACKEND_UNAVAILABLE = "backend_unavailable"
    SCOPE_UNAVAILABLE = "scope_unavailable"


class InfraQuery(BaseModel):
    """One query a person, their agent or a ticket's cues made, and what came of it."""

    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    via = models.CharField(max_length=8, choices=_choices(InfraVia))
    agent_turn = models.ForeignKey(
        "agent.AgentTurn",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="infra_queries",
    )
    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    backend = models.CharField(max_length=16, choices=_choices(InfraBackend))
    # The backend that did not answer, which may not be the one the read was aimed at.
    failed_backend = models.CharField(
        max_length=16, choices=_choices(InfraBackend), null=True, blank=True
    )
    kind = models.CharField(max_length=16, choices=_choices(InfraQueryKind))
    compiled = models.TextField()
    projects = ArrayField(models.CharField(max_length=64), default=list)
    outcome = models.CharField(max_length=24, choices=_choices(InfraOutcome))
    refusal = models.CharField(max_length=40, null=True, blank=True)
    # The check a refused query failed, a `QueryCheck` value.
    refusal_reason = models.CharField(max_length=24, null=True, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    rows = models.PositiveIntegerField(default=0)
    withheld = models.PositiveIntegerField(default=0)
    truncated = models.BooleanField(default=False)
    link = models.TextField(blank=True, default="")

    class Meta(BaseModel.Meta):
        db_table = "infra_queries"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(via=InfraVia.CUE.value, actor__isnull=True)
                    | (~models.Q(via=InfraVia.CUE.value) & models.Q(actor__isnull=False))
                ),
                name="infra_queries_no_actor_only_for_cues",
            ),
            models.CheckConstraint(
                condition=~models.Q(via=InfraVia.CUE.value) | models.Q(ticket__isnull=False),
                name="infra_queries_cue_names_its_ticket",
            ),
        ]


class CustomerTier(StrEnum):
    STANDARD = "standard"
    BUSINESS = "business"
    ENTERPRISE = "enterprise"


class CustomerLookup(StrEnum):
    """What a ticket's customer lookup found (BR-F17-21)."""

    FOUND = "found"
    NONE = "none"
    UNAVAILABLE = "unavailable"


class Customer(BaseModel):
    """A customer company: a Keystone domain, with the display name and tier Keystone lacks."""

    name = models.CharField(max_length=120, unique=True)
    keystone_domain_id = models.CharField(max_length=64, unique=True)
    tier = models.CharField(max_length=16, choices=_choices(CustomerTier))
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(BaseModel.Meta):
        db_table = "infra_customers"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tier__in=[t.value for t in CustomerTier]),
                name="infra_customers_tier_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CueRunQuerySet(models.QuerySet["CueRun"]):
    def recheckable(self, ticket_id: uuid.UUID) -> CueRun | None:
        """The latest finished handoff, report or re-check run of the ticket that holds cues."""
        return (
            self.filter(ticket_id=ticket_id, finished_at__isnull=False, cues__isnull=False)
            .filter(
                models.Q(transfer__isnull=False)
                | models.Q(at_report=True)
                | models.Q(rechecks__isnull=False)
            )
            .order_by("-started_at")
            .distinct()
            .first()
        )

    def of_first_handoff(self) -> Self:
        """The runs a ticket's first hand-off started, one per ticket."""
        earlier = Transfer.objects.filter(
            ticket=models.OuterRef("ticket"),
            after_status__kind=StatusKind.ACTIVE.value,
            committed_at__lt=models.OuterRef("transfer__committed_at"),
        )
        return self.filter(
            ~models.Exists(earlier),
            transfer__after_status__kind=StatusKind.ACTIVE.value,
            transfer__committed_at__isnull=False,
        )

    def rechecking(self, ticket_id: uuid.UUID, since: datetime) -> bool:
        """Whether a re-check of the ticket started at or after `since`, or is still running."""
        rechecks = self.filter(ticket_id=ticket_id, rechecks__isnull=False)
        return (
            rechecks.filter(started_at__gte=since).exists()
            or rechecks.filter(outcome=CueRunOutcome.RUNNING.value).exists()
        )

    def shown_for(self, ticket_id: uuid.UUID) -> Self:
        """The ticket's report-time run, its latest handoff run and every run a person started
        after it, oldest first, with their resources and cues."""
        runs = self.filter(ticket_id=ticket_id)
        handoff = runs.filter(transfer__isnull=False).order_by("-started_at").first()
        shown = (
            runs.filter(transfer__isnull=True)
            if handoff is None
            else runs.filter(
                models.Q(pk=handoff.pk)
                | models.Q(at_report=True)
                | models.Q(transfer__isnull=True, started_at__gte=handoff.started_at)
            )
        )
        return (
            shown.order_by("started_at")
            .select_related("started_by")
            .prefetch_related("resources__cues", "cues")
        )


class CueRun(BaseModel):
    """One collection of a ticket's cues: when it was filed from the Help Box, at a handoff, or
    for a resource a person linked."""

    ticket = models.ForeignKey("tickets.Ticket", on_delete=models.CASCADE, related_name="cue_runs")
    transfer = models.OneToOneField(
        "lifecycle.Transfer", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    window_start = models.DateTimeField(null=True, blank=True)
    window_end = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(
        max_length=20, choices=_choices(CueRunOutcome), default=CueRunOutcome.RUNNING.value
    )
    at_report = models.BooleanField(default=False)
    rechecks = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    objects = CueRunQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "infra_cue_runs"
        indexes = [models.Index(fields=["ticket", "-started_at"], name="idx_cue_run_ticket")]
        constraints = [
            models.UniqueConstraint(
                fields=["ticket"], condition=models.Q(at_report=True), name="uq_cue_run_report"
            ),
        ]


class CategoryCueTemplate(BaseModel):
    """One template a ticket category carries as its baseline, or the whole overview set when
    `template` is `overview`."""

    category = models.ForeignKey(
        "categories.Category", on_delete=models.CASCADE, related_name="cue_templates"
    )
    template = models.CharField(max_length=40)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta(BaseModel.Meta):
        db_table = "category_cue_templates"
        ordering = ["category", "sort_order", "template"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "template"], name="uq_category_cue_template"
            ),
        ]


class TicketResourceQuerySet(models.QuerySet["TicketResource"]):
    def servers_at_handoff(self, ticket: Ticket) -> TicketResourceQuerySet:
        """The servers the ticket's latest finished hand-off cue run linked, in link order."""
        latest = (
            CueRun.objects.filter(
                ticket=ticket, transfer__isnull=False, outcome=CueRunOutcome.DONE.value
            )
            .order_by("-started_at")
            .values("pk")[:1]
        )
        return self.filter(run__in=latest, kind=ResourceKind.SERVER.value)


class TicketResource(BaseModel):
    """A cloud resource a cue run linked its ticket to, and how it came to."""

    run = models.ForeignKey(CueRun, on_delete=models.CASCADE, related_name="resources")
    seq = models.PositiveSmallIntegerField()
    project_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=8, choices=_choices(ResourceKind))
    resource_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    source = models.CharField(max_length=16, choices=_choices(ResourceSource))
    token = models.CharField(max_length=255, null=True, blank=True)

    objects = TicketResourceQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "infra_ticket_resources"
        ordering = ["seq"]
        constraints = [
            models.UniqueConstraint(fields=["run", "resource_id"], name="uq_ticket_resource"),
        ]


class TicketCue(BaseModel):
    """One cue of a run: a fixed template's result about one resource, or an overview row."""

    run = models.ForeignKey(CueRun, on_delete=models.CASCADE, related_name="cues")
    resource = models.ForeignKey(
        TicketResource, on_delete=models.CASCADE, null=True, blank=True, related_name="cues"
    )
    seq = models.PositiveSmallIntegerField()
    template = models.CharField(max_length=40)
    status = models.CharField(max_length=12, choices=_choices(CueStatus))
    summary = models.TextField()
    evidence = models.JSONField(default=dict)
    query = models.ForeignKey(
        InfraQuery, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    link = models.TextField(null=True, blank=True)
    change = models.CharField(max_length=12, null=True, blank=True, choices=_choices(CueChange))
    before = models.TextField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "infra_ticket_cues"
        ordering = ["seq"]


class ResourcePickQuerySet(models.QuerySet["ResourcePick"]):
    def of_ticket(self, ticket: Ticket) -> Self:
        """The picks the ticket's reporter pressed in the agent conversation that opened it, on
        the turns after the conversation's previous handed-off turn and up to the ticket's own,
        in the order they were pressed; none for a ticket no agent turn opened."""
        from apps.agent.models import AgentTurnState

        turn = ticket.agent_turn
        if turn is None:
            return self.none()
        previous = (
            type(turn)
            .objects.filter(
                conversation_id=turn.conversation_id,
                seq__lt=turn.seq,
                state=AgentTurnState.HANDED_OFF.value,
            )
            .aggregate(seq=models.Max("seq"))["seq"]
        )
        picks = self.filter(
            turn__conversation_id=turn.conversation_id,
            turn__seq__lte=turn.seq,
            person_id=ticket.reporter_id,
        )
        if previous is not None:
            picks = picks.filter(turn__seq__gt=previous)
        return picks.order_by("turn__seq", "picked_at")


class ResourcePick(BaseModel):
    """A server, volume or network a person pressed on a choice card in their agent
    conversation, with the turn the press sent, checked against their own projects when it was
    pressed."""

    conversation = models.ForeignKey(
        "agent.AgentConversation", on_delete=models.CASCADE, related_name="+"
    )
    turn = models.ForeignKey("agent.AgentTurn", on_delete=models.CASCADE, related_name="+")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=8, choices=_choices(ResourceKind))
    resource_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    picked_at = models.DateTimeField(auto_now_add=True)

    objects = ResourcePickQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "infra_resource_picks"
        constraints = [
            models.UniqueConstraint(fields=["turn", "resource_id"], name="uq_resource_pick"),
        ]


class HelpRequestQuerySet(models.QuerySet["HelpRequest"]):
    def filed_since(self, person_id: uuid.UUID, since: datetime) -> int:
        """How many requests the person filed since `since`."""
        return self.filter(person_id=person_id, created_at__gte=since).count()

    def earlier(
        self, ticket: Ticket, resource_id: str, project_id: str | None, days: int
    ) -> list[str]:
        """The public IDs of the other tickets opened in the `days` before `ticket` that were
        filed about, or whose cues linked, the resource or its project, newest first."""
        since = ticket.created_at - timedelta(days=days)
        same = models.Q(resource_id=resource_id)
        if project_id:
            same |= models.Q(project_id=project_id)
        filed_ids = self.filter(same, ticket__isnull=False).values_list("ticket_id", flat=True)
        linked_ids = TicketResource.objects.filter(same).values_list("run__ticket_id", flat=True)
        from apps.tickets.models import Ticket

        return list(
            Ticket.objects.filter(
                models.Q(pk__in=filed_ids) | models.Q(pk__in=linked_ids),
                created_at__gte=since,
                created_at__lte=ticket.created_at,
            )
            .exclude(pk=ticket.pk)
            .order_by("-created_at")
            .values_list("public_id", flat=True)
        )


class HelpRequest(BaseModel):
    """A ticket a person filed from the cloud console's Help Box: the resource and problem they
    chose, the cloud request it is about, and the ticket it opened once it is open."""

    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    filing_id = models.UUIDField()
    ticket = models.OneToOneField(
        "tickets.Ticket",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="help_request",
    )
    problem = models.CharField(max_length=16, choices=_choices(HelpProblem))
    kind = models.CharField(max_length=8, choices=_choices(ResourceKind))
    resource_id = models.CharField(max_length=64)
    project_id = models.CharField(max_length=64, null=True, blank=True)
    resource_name = models.CharField(max_length=255, null=True, blank=True)
    cloud_request_id = models.CharField(max_length=64, null=True, blank=True)
    request_status = models.PositiveSmallIntegerField(null=True, blank=True)
    request_action = models.CharField(max_length=40, null=True, blank=True)
    request_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = HelpRequestQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "infra_help_requests"
        constraints = [
            models.UniqueConstraint(fields=["person", "filing_id"], name="uq_help_request"),
        ]
        indexes = [models.Index(fields=["person", "-created_at"], name="idx_help_request_person")]

    def is_verified(self) -> bool:
        """Whether the cloud confirmed the resource is in one of the person's projects."""
        return self.project_id is not None
