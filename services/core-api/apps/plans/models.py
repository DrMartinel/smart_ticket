"""Runbook plans, their replays, the intentions they start and the offline loop's runs (F23,
ADR-0079)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import models

from apps.core.models import BaseModel
from apps.itsm_mock.models import Runbook
from apps.plans.domain.predicates import parse
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    SELECTABLE,
    Goal,
    IntentionMode,
    IntentionState,
    LoopState,
    PlanState,
    Split,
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
    created_at = models.DateTimeField(auto_now_add=True)

    objects = PlanQuerySet.as_manager()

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
        )

    def goal_enum(self) -> Goal:
        return Goal(self.goal)

    def shadow_ends_at(self) -> datetime | None:
        """When a person may first turn this version live."""
        from datetime import timedelta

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
