"""Runbook plans, their replays, the intentions they start and the offline loop's runs (F23,
ADR-0079)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import models

from apps.core.models import BaseModel
from apps.infra.models import TicketResource
from apps.itsm_mock.models import Runbook
from apps.plans.domain.predicates import parse
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    FAILED_STATES,
    SELECTABLE,
    Goal,
    IntentionMode,
    IntentionState,
    LiveBlocker,
    LiveResults,
    LoopState,
    PlanState,
    Split,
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
        """The context as a set, equal for versions that differ only in order or in whether a
        limit is a preset or the same number typed."""
        bounds = settings.THRESHOLDS.plans.bounds

        def plain(value: Any) -> Any:
            if isinstance(value, list):
                return sorted(value)
            if isinstance(value, dict):
                limit = value["number"] if "number" in value else bounds.get(value["threshold"])
                return value if limit is None else float(limit)
            return value

        return frozenset(
            json.dumps({k: plain(v) for k, v in p.items()}, sort_keys=True) for p in self.context
        )

    def test_outcome(self) -> TestOutcome:
        """How the newest replay of each split came out, taken together."""
        newest: dict[str, PlanEvaluation] = {}
        for e in sorted(self.evaluations.all(), key=lambda e: e.created_at):
            newest[e.split] = e
        failed = [e for e in newest.values() if not e.passed]
        if not newest:
            return TestOutcome.NONE
        if not failed:
            return TestOutcome.PASSED
        return (
            TestOutcome.MORE_TICKETS if all(e.needs_tickets for e in failed) else TestOutcome.FAILED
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

    def shadow_on_real_closed_tickets(self, plan: Plan) -> PlanIntentionQuerySet:
        """What `plan` would have done in shadow on resolved tickets no simulated day wrote."""
        return self.filter(
            plan=plan,
            mode=IntentionMode.SHADOW.value,
            ticket__resolved_at__isnull=False,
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
    rounds = models.JSONField(default=list)
    best_context = models.JSONField(null=True, blank=True)
    result_plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "plan_loop_runs"
        ordering = ["-created_at"]

    def summary(self) -> dict[str, Any]:
        return {"state": self.state, "stop": self.stop, "rounds": len(self.rounds)}
