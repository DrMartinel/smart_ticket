"""Response shapes for the runbook plan endpoints (F23)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from django.conf import settings
from ninja import Schema

from apps.plans.domain.vocabulary import FAILED_STATES


class PlanEvaluationOut(Schema):
    split: str
    score: dict[str, Any]
    impacts: list[int]
    passed: bool
    problems: list[str]
    created_at: datetime


class ShadowRecordOut(Schema):
    right: int
    wrong_tickets: list[str]
    needed: int


class ShadowPickOut(Schema):
    ticket: str
    resource_id: str
    resource_name: str | None
    created_at: datetime
    staff: str


class LiveResultsOut(Schema):
    started: int
    worked: int
    needs_person: int
    running: int


class PlanPreviewOut(Schema):
    problems: list[str]
    tickets: int
    right: int
    wrong: int
    missed: int
    wrong_tickets: list[str]
    idle: list[int]


class PlanReadinessOut(Schema):
    goal: str
    runbook: str
    tickets: int
    right: int
    right_needed: int
    wrong: int
    wrong_needed: int
    can_test: bool
    can_suggest: bool
    runs: int
    runs_needed: int
    can_draft: bool


class PlanOut(Schema):
    code: str
    version: int
    goal: str
    runbook: str
    context: list[dict[str, Any]]
    covered: dict[str, list[str]]
    state: str
    reason: str
    drafted_by: str | None
    loop_run: uuid.UUID | None
    approved_by: str | None
    approved_at: datetime | None
    shadow_started_at: datetime | None
    shadow_ends_at: datetime | None
    made_live_by: str | None
    made_live_at: datetime | None
    retired_at: datetime | None
    created_at: datetime
    evaluations: list[PlanEvaluationOut]
    # Only the plan list fills these: how a shadow period and the live runs are going.
    record: ShadowRecordOut | None = None
    blockers: list[str] = []
    picks: list[ShadowPickOut] = []
    results: LiveResultsOut | None = None
    paused_at: datetime | None = None
    cannot_act: str = ""
    test_outcome: str = "none"
    # Whether a test found a server it would have started wrongly.
    made_mistake: bool = False
    runbook_on: bool = True

    @staticmethod
    def resolve_runbook_on(obj: Any) -> bool:
        return bool(obj.runbook.is_runnable())

    @staticmethod
    def resolve_made_mistake(obj: Any) -> bool:
        return bool(obj.would_have_been_wrong())

    @staticmethod
    def resolve_test_outcome(obj: Any) -> str:
        return obj.test_outcome().value

    @staticmethod
    def resolve_runbook(obj: Any) -> str:
        return str(obj.runbook.code)

    @staticmethod
    def resolve_drafted_by(obj: Any) -> str | None:
        return obj.drafted_by.username if obj.drafted_by else None

    @staticmethod
    def resolve_loop_run(obj: Any) -> uuid.UUID | None:
        return obj.loop_run_id

    @staticmethod
    def resolve_approved_by(obj: Any) -> str | None:
        return obj.approved_by.username if obj.approved_by else None

    @staticmethod
    def resolve_made_live_by(obj: Any) -> str | None:
        return obj.made_live_by.username if obj.made_live_by else None

    @staticmethod
    def resolve_shadow_ends_at(obj: Any) -> datetime | None:
        return obj.shadow_ends_at()

    @staticmethod
    def resolve_evaluations(obj: Any) -> list[Any]:
        return list(obj.evaluations.all())


class PlanIntentionOut(Schema):
    id: uuid.UUID
    ticket: str
    plan: str
    version: int
    resource_id: str
    resource_name: str | None = None
    project_id: str
    mode: str
    state: str
    beliefs: dict[str, Any]
    reason_code: str
    detail: str
    created_at: datetime
    sent_at: datetime | None
    checked_at: datetime | None
    ticket_done: bool = False
    # Whether the start did not work and nobody has acted on it since.
    needs_person: bool = False

    @staticmethod
    def resolve_needs_person(obj: Any) -> bool:
        return obj.state in FAILED_STATES and obj.ticket.resolved_at is None and not obj.followed

    @staticmethod
    def resolve_ticket_done(obj: Any) -> bool:
        return obj.ticket.resolved_at is not None

    @staticmethod
    def resolve_ticket(obj: Any) -> str:
        return str(obj.ticket.public_id)

    @staticmethod
    def resolve_plan(obj: Any) -> str:
        return str(obj.plan.code)

    @staticmethod
    def resolve_version(obj: Any) -> int:
        return int(obj.plan.version)


class LoopScoreOut(Schema):
    right: int
    wrong: int
    missed: int


class PlanLoopRunOut(Schema):
    id: uuid.UUID
    code: str
    goal: str
    runbook: str
    state: str
    stop: str
    dataset_counts: dict[str, int]
    # The tickets whose fix it learned from.
    source_tickets: list[str] = []
    rounds: list[dict[str, Any]]
    best_context: list[dict[str, Any]] | None
    result_version: int | None
    # The version it started from; None for runs made before it was kept.
    base_version: int | None = None
    # How the starting conditions, and the suggested ones, did on past tickets.
    yours: LoopScoreOut | None = None
    suggested: LoopScoreOut | None = None
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    choice: str = ""
    # The attempt it is on, and how many it may make.
    attempt: int = 0
    max_attempts: int = 0
    error: str
    requested_by: str
    created_at: datetime
    finished_at: datetime | None
    # Whether it still waits for a worker long after it was asked for.
    late: bool = False

    @staticmethod
    def resolve_late(obj: Any) -> bool:
        return bool(obj.is_late())

    @staticmethod
    def resolve_runbook(obj: Any) -> str:
        return str(obj.runbook.code)

    @staticmethod
    def resolve_base_version(obj: Any) -> int | None:
        return obj.base_plan.version if obj.base_plan else None

    @staticmethod
    def resolve_yours(obj: Any) -> dict[str, int] | None:
        return cast("dict[str, int] | None", obj.yours())

    @staticmethod
    def resolve_suggested(obj: Any) -> dict[str, int] | None:
        return cast("dict[str, int] | None", obj.suggested())

    @staticmethod
    def resolve_added(obj: Any) -> list[dict[str, Any]]:
        return list(obj.added())

    @staticmethod
    def resolve_removed(obj: Any) -> list[dict[str, Any]]:
        return list(obj.removed())

    @staticmethod
    def resolve_attempt(obj: Any) -> int:
        return int(obj.attempt())

    @staticmethod
    def resolve_max_attempts(obj: Any) -> int:
        return settings.THRESHOLDS.plans.max_rounds

    @staticmethod
    def resolve_result_version(obj: Any) -> int | None:
        return obj.result_plan.version if obj.result_plan else None

    @staticmethod
    def resolve_requested_by(obj: Any) -> str:
        return str(obj.requested_by.username)


class BeliefOut(Schema):
    name: str
    kind: str
    values: list[str]
    ops: list[str]
    meaning: str
    unit: str = ""
    # How far back before the ticket it looks; 0 for a single moment.
    lookback_minutes: int = 0
    # Whether only some tickets read it.
    on_demand: bool = False


class PlanCatalogOut(Schema):
    goals: list[str]
    beliefs: list[BeliefOut]
    bounds: dict[str, float]
    max_predicates: int
    automation_on: bool
    runbooks: list[str]
