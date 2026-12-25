"""Runbook plans, their replays, the intentions they start and the offline loop's runs (F23,
ADR-0079)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core.models import BaseModel
from apps.infra.models import TicketResource
from apps.itsm_mock.models import Runbook
from apps.plans.domain.predicates import meaning_of, parse
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    FAILED_STATES,
    SELECTABLE,
    Goal,
    IntentionMode,
    IntentionState,
    LiveBlocker,
    LiveResults,
    LoopChoice,
    LoopState,
    PlanState,
    Split,
    ShadowPick,
    ShadowRecord,
    TestOutcome,
    Told,
)


def _choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


class PlanQuerySet(models.QuerySet["Plan"]):
    def selectable(self) -> PlanQuerySet:
        """Versions in shadow or live, with their runbooks."""
        return self.filter(state__in=[s.value for s in SELECTABLE]).select_related("runbook")

    def latest_of(self, code: str) -> Plan | None:
        return self.filter(code=code).order_by("-version").first()


class Plan(BaseModel):
    """One version of a plan: for its goal, when its context holds, run its runbook."""

    code = models.CharField(max_length=64)
    version = models.PositiveIntegerField()
    goal = models.CharField(max_length=32, choices=_choices(Goal))
    runbook = models.ForeignKey(Runbook, on_delete=models.PROTECT, related_name="plans")
    context = models.JSONField(default=list)
    # What its correct starts covered when it was approved; a version in shadow or live acts only
    # inside it, so an empty one acts on nothing.
    covered = models.JSONField(default=dict)
    state = models.CharField(
        max_length=10, choices=_choices(PlanState), default=PlanState.DRAFT.value
    )
    reason = models.TextField()
    drafted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    loop_run = models.ForeignKey(
        "plans.PlanLoopRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    shadow_started_at = models.DateTimeField(null=True, blank=True)
    made_live_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    made_live_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)
    # When repeated failures sent it back from live to shadow; cleared when it turns live again.
    paused_at = models.DateTimeField(null=True, blank=True)
    # What its people were last told about its shadow period.
    told = models.CharField(max_length=10, choices=_choices(Told), blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = PlanQuerySet.as_manager()

    # Set by the plan list, for the page: how it is watching and how its starts went.
    record: ShadowRecord | None = None
    blockers: Sequence[LiveBlocker] = ()
    picks: Sequence[ShadowPick] = ()
    results: LiveResults | None = None
    # Why a live version can't act now.
    cannot_act: str = ""

    class Meta(BaseModel.Meta):
        db_table = "runbook_plans"
        ordering = ["code", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="uq_runbook_plan_version"),
            models.UniqueConstraint(
                fields=["code"],
                condition=models.Q(state="live"),
                name="uq_runbook_plan_one_live",
            ),
        ]

    def title(self) -> str:
        """The version as a person reads it: "Start stopped server v2"."""
        return f"{self.code.replace('_', ' ').capitalize()} v{self.version}"

    def spec(self) -> PlanSpec:
        """The version as selection and replay read it."""
        caps = settings.THRESHOLDS.plans
        return PlanSpec(
            self.code,
            self.version,
            Goal(self.goal),
            PlanState(self.state),
            parse(self.context, caps.bounds, caps.max_predicates),
            self.runbook.is_runnable(),
            None if self.state == PlanState.DRAFT.value else self.covered,
        )

    def conditions(self) -> frozenset[str]:
        """The context as a set, equal for versions whose conditions mean the same."""
        bounds = settings.THRESHOLDS.plans.bounds
        return frozenset(meaning_of(p, bounds) for p in self.context)

    def newest_evaluations(self) -> list[PlanEvaluation]:
        """The newest replay of each split."""
        newest: dict[str, PlanEvaluation] = {}
        for e in sorted(self.evaluations.all(), key=lambda e: e.created_at):
            newest[e.split] = e
        return list(newest.values())

    def test_outcome(self) -> TestOutcome:
        """How the newest replay of each split came out, taken together."""
        newest = self.newest_evaluations()
        failed = [e for e in newest if not e.passed]
        if not newest:
            return TestOutcome.NONE
        if not failed:
            return TestOutcome.PASSED
        return (
            TestOutcome.MORE_TICKETS if all(e.needs_tickets for e in failed) else TestOutcome.FAILED
        )

    def would_have_been_wrong(self) -> bool:
        """Whether a newest replay started a server staff left alone, on the older tickets too."""
        return any(
            not e.passed and (e.score.get("false_fires") or e.score.get("older_false_fires"))
            for e in self.newest_evaluations()
        )

    def goal_enum(self) -> Goal:
        return Goal(self.goal)

    def shadow_ends_at(self) -> datetime | None:
        """When a person may first turn this version live."""
        if self.shadow_started_at is None:
            return None
        return self.shadow_started_at + timedelta(days=settings.THRESHOLDS.plans.shadow_days)


class PlanEvaluation(BaseModel):
    """One replay of a plan version on one split, as core-api scored it."""

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="evaluations")
    split = models.CharField(max_length=12, choices=_choices(Split))
    score = models.JSONField(default=dict)
    impacts = models.JSONField(default=list)
    passed = models.BooleanField()
    problems = models.JSONField(default=list)
    # It failed only because too few past tickets could prove it.
    needs_tickets = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "plan_evaluations"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan"],
                condition=models.Q(split="holdout"),
                name="uq_plan_holdout_once",
            ),
        ]


class PlanIntentionQuerySet(models.QuerySet["PlanIntention"]):
    def recent_on(self, resource_ids: list[str], since: datetime) -> frozenset[str]:
        """The resources among `resource_ids` with a live intention at or after `since`."""
        return frozenset(
            self.filter(
                resource_id__in=resource_ids,
                mode=IntentionMode.LIVE.value,
                created_at__gte=since,
            ).values_list("resource_id", flat=True)
        )

    @staticmethod
    def followed() -> models.Q:
        """Whether, after an intention, a live plan or a person's finished change acted on the
        same server for the same ticket."""
        again = PlanIntention.objects.filter(
            ticket=models.OuterRef("ticket"),
            resource_id=models.OuterRef("resource_id"),
            mode=IntentionMode.LIVE.value,
            created_at__gt=models.OuterRef("created_at"),
        )
        by_hand = AuditLog.objects.alias(target=KeyTextTransform("target_id", "payload")).filter(
            event="infra_change",
            actor_type="human",
            ticket_id=models.OuterRef("ticket_id"),
            payload__outcome="done",
            target=models.OuterRef("resource_id"),
            occurred_at__gt=models.OuterRef("created_at"),
        )
        return models.Exists(again) | models.Exists(by_hand)

    def with_followed(self) -> PlanIntentionQuerySet:
        """Each intention with whether anything was done about its server since."""
        return self.annotate(followed=self.followed())

    def waiting(self) -> PlanIntentionQuerySet:
        """Starts that did not work, on open tickets, with nothing done about them since."""
        return self.filter(
            ~self.followed(),
            state__in=[s.value for s in FAILED_STATES],
            ticket__resolved_at__isnull=True,
        )

    def with_ticket_and_servers(self) -> PlanIntentionQuerySet:
        """Each intention with its ticket and the servers its cue run linked."""
        return self.select_related("ticket", "cue_run__ticket").prefetch_related(
            "cue_run__resources"
        )

    def with_resource_name(self) -> PlanIntentionQuerySet:
        """Each intention with its server's name as its cue run read it."""
        return self.annotate(
            resource_name=models.Subquery(
                TicketResource.objects.filter(
                    run_id=models.OuterRef("cue_run_id"),
                    resource_id=models.OuterRef("resource_id"),
                ).values("name")[:1]
            )
        )

    def newest_of_each_kind(self, limit: int) -> list[PlanIntention]:
        """The newest `limit` that failed, that ran live and that only watched, newest first."""
        kinds = (
            models.Q(state__in=[s.value for s in FAILED_STATES]),
            models.Q(mode=IntentionMode.LIVE.value),
            models.Q(mode=IntentionMode.SHADOW.value),
        )
        found = {i.pk: i for kind in kinds for i in self.filter(kind)[:limit]}
        return sorted(found.values(), key=lambda i: i.created_at, reverse=True)

    def results(self, plan: Plan) -> LiveResults:
        """How `plan`'s live runs ended."""
        states = list(
            self.filter(plan=plan, mode=IntentionMode.LIVE.value).values_list("state", flat=True)
        )
        worked = states.count(IntentionState.SUCCEEDED.value)
        running = sum(s in (IntentionState.PENDING, IntentionState.SENT) for s in states)
        return LiveResults(len(states), worked, len(states) - worked - running, running)

    def shadow_on_real_tickets(self, plan: Plan) -> PlanIntentionQuerySet:
        """What `plan` would have done in shadow on tickets no simulated day wrote."""
        return self.filter(
            plan=plan,
            mode=IntentionMode.SHADOW.value,
            ticket__is_simulated=False,
            created_at__gte=plan.shadow_started_at or plan.created_at,
        )

    def keeps_failing(self, plan: Plan, in_a_row: int) -> bool:
        """Whether the newest `in_a_row` finished starts since `plan` turned live all failed or
        had their ticket reopened."""
        newest = list(
            self.filter(plan=plan, mode=IntentionMode.LIVE.value, created_at__gte=plan.made_live_at)
            .exclude(state__in=[IntentionState.PENDING.value, IntentionState.SENT.value])
            .order_by("-created_at")
            .values_list("state", "ticket__reopened_count")[:in_a_row]
        )
        return len(newest) == in_a_row and all(
            state in FAILED_STATES or reopened for state, reopened in newest
        )


class PlanIntention(BaseModel):
    """A plan version committed to on one resource of one ticket: in shadow, what it would have
    done; live, what it did and whether its goal was reached."""

    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.CASCADE, related_name="plan_intentions"
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="intentions")
    cue_run = models.ForeignKey(
        "infra.CueRun", on_delete=models.PROTECT, related_name="plan_intentions"
    )
    resource_id = models.CharField(max_length=64)
    project_id = models.CharField(max_length=64)
    mode = models.CharField(max_length=8, choices=_choices(IntentionMode))
    state = models.CharField(max_length=20, choices=_choices(IntentionState))
    beliefs = models.JSONField(default=dict)
    recheck_run = models.ForeignKey(
        "infra.CueRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reason_code = models.CharField(max_length=40, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)

    # Set by `with_resource_name`.
    resource_name: str | None = None

    objects = PlanIntentionQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "plan_intentions"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["resource_id", "-created_at"], name="idx_intention_res")]
        constraints = [
            models.UniqueConstraint(
                fields=["cue_run", "plan", "resource_id"], name="uq_intention_per_run"
            ),
        ]


class PlanLoopRunQuerySet(models.QuerySet["PlanLoopRun"]):
    def fail_overdue(self) -> int:
        """Fails the runs still queued or running after `plans.loop_timeout_minutes`; how many."""
        minutes = settings.THRESHOLDS.plans.loop_timeout_minutes
        now = timezone.now()
        return self.filter(
            state__in=[LoopState.QUEUED.value, LoopState.RUNNING.value],
            created_at__lt=now - timedelta(minutes=minutes),
        ).update(state=LoopState.FAILED.value, error="timed out", finished_at=now)


class PlanLoopRun(BaseModel):
    """One run of the offline loop: harvest, split, draft, lint, replay, revise (BR-F23-12)."""

    code = models.CharField(max_length=64)
    goal = models.CharField(max_length=32, choices=_choices(Goal))
    runbook = models.ForeignKey(Runbook, on_delete=models.PROTECT, related_name="+")
    base_context = models.JSONField(default=list)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    state = models.CharField(
        max_length=10, choices=_choices(LoopState), default=LoopState.QUEUED.value
    )
    stop = models.CharField(max_length=20, blank=True, default="")
    dataset_counts = models.JSONField(default=dict)
    # The public ids of the tickets whose fix it learned from.
    source_tickets = models.JSONField(default=list)
    rounds = models.JSONField(default=list)
    best_context = models.JSONField(null=True, blank=True)
    result_plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # The version it started from.
    base_plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    choice = models.CharField(
        max_length=10, choices=_choices(LoopChoice), blank=True, default=LoopChoice.NONE.value
    )
    chosen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    chosen_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = PlanLoopRunQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "plan_loop_runs"
        ordering = ["-created_at"]

    def is_late(self) -> bool:
        """Whether no worker has picked it up within `plans.loop_late_minutes`."""
        minutes = settings.THRESHOLDS.plans.loop_late_minutes
        return (
            self.state == LoopState.QUEUED.value
            and self.created_at < timezone.now() - timedelta(minutes=minutes)
        )

    def added(self) -> list[dict[str, Any]]:
        """The conditions the suggestion has and the starting ones lack."""
        return self._missing_from(self.base_context, self.best_context or [])

    def removed(self) -> list[dict[str, Any]]:
        """The starting conditions the suggestion drops."""
        if self.best_context is None:
            return []
        return self._missing_from(self.best_context, self.base_context)

    def has_suggestion(self) -> bool:
        """Whether it finished with conditions that differ from the ones it started from."""
        return self.state == LoopState.DONE.value and bool(self.added() or self.removed())

    def yours(self) -> dict[str, int] | None:
        """How the starting conditions did on past tickets, once scored."""
        return self._result(self.rounds[0]) if self.rounds else None

    def suggested(self) -> dict[str, int] | None:
        """How the suggestion did on past tickets; None without one."""
        if not self.has_suggestion():
            return None
        found = [r for r in self.rounds if r["context"] == self.best_context and "train" in r]
        return self._result(found[-1]) if found else None

    def attempt(self) -> int:
        """The drafting attempt it is on, or ended on."""
        made = max((r["round"] for r in self.rounds), default=0)
        if self.state != LoopState.RUNNING.value:
            return int(made)
        return int(min(made + 1, settings.THRESHOLDS.plans.max_rounds))

    @staticmethod
    def _missing_from(
        context: list[dict[str, Any]], other: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """The predicates of `other` that say nothing `context` says."""
        bounds = settings.THRESHOLDS.plans.bounds
        said = {meaning_of(p, bounds) for p in context}
        return [p for p in other if meaning_of(p, bounds) not in said]

    @staticmethod
    def _result(row: dict[str, Any]) -> dict[str, int]:
        """One round's fires on the training and validation tickets together."""
        parts = (row["train"], row["validation"])
        return {
            "right": sum(p["true_fires"] for p in parts),
            "wrong": sum(p["false_fires"] for p in parts),
            "missed": sum(p["misses"] for p in parts),
        }

    def summary(self) -> dict[str, Any]:
        return {"state": self.state, "stop": self.stop, "rounds": len(self.rounds)}
