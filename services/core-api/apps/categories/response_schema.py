"""Response shapes of the category endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from infrastructure.dtos import (
    EvalMetricsOut,
    GenerateCategorySeedsResponse,
    OptimizeRoundOut,
    SampleMisclassificationOut,
    SeedReviewSummaryOut,
    SyntheticSeedOut,
)


class CategoryOut(Schema):
    slug: str
    name: str
    description: str
    is_active: bool
    is_security: bool
    is_routable: bool
    is_private: bool = False
    sort_order: int
    version: int


class CategoryEvalRunOut(Schema):
    id: UUID
    category_slug: str
    status: str
    mode: str
    effective_mode: str = ""
    trigger: str = "manual"
    auto_apply_if_safe: bool = False
    auto_applied: bool = False
    auto_apply_reason: str = ""
    initial_description: str
    suggested_description: str = ""
    seed_count: int = 0
    improved: bool = False
    baseline_metrics: EvalMetricsOut | None = None
    suggested_metrics: EvalMetricsOut | None = None
    fixed: list[SampleMisclassificationOut] = Field(default_factory=list)
    broken: list[SampleMisclassificationOut] = Field(default_factory=list)
    rounds: list[OptimizeRoundOut] = Field(default_factory=list)
    dataset_counts: dict[str, Any] = Field(default_factory=dict)
    jev_calls: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0
    error_message: str = ""
    created_at: datetime
    completed_at: datetime | None = None
    applied_at: datetime | None = None

    @staticmethod
    def resolve_category_slug(obj: Any) -> str:
        return obj.category.slug

    @staticmethod
    def resolve_seed_count(obj: Any) -> int:
        return len(obj.seed_examples_masked or [])


class ReviewDriftSweepOut(Schema):
    triggered_slugs: list[str] = Field(default_factory=list)
    skipped_slugs: list[str] = Field(default_factory=list)
    override_counts: dict[str, int] = Field(default_factory=dict)


class CategoryReadinessOut(Schema):
    slug: str
    stage: Literal["day0_synthetic", "shadow_validation", "ready", "live_monitored"]
    recommended_dataset_source: Literal["synthetic_only", "hybrid"]
    high_trust_ticket_count: int
    reviewed_ticket_count: int
    total_real_tickets: int
    min_real_tickets_for_hybrid: int
    is_routable: bool
    # Whether the newest run that scored the current description passed, and on made-up tickets.
    has_eval_passed: bool
    passed_on_synthetic: bool = False
    owning_team: str | None = None
    next_step: str


class TagHealthRowOut(Schema):
    slug: str
    name: str
    is_routable: bool
    is_security: bool
    total_tickets: int
    primary_tickets: int
    override_count: int
    override_rate: float
    co_firing_count: int
    co_firing_rate: float
    hitl_count: int
    hitl_rate: float
    latest_eval_f1: float | None = None
    latest_border_overlaps: int = 0
    drift_status: Literal["healthy", "watch", "drift"]


class TagPairOverlapOut(Schema):
    tag_a: str
    tag_b: str
    co_fire_count: int
    override_a_to_b: int
    override_b_to_a: int
    total_friction: int
    sample_ticket_ids: list[str] = Field(default_factory=list)


class TagsReportOut(Schema):
    window_days: int
    generated_at: datetime
    total_tickets: int
    multi_tag_rate: float
    tags: list[TagHealthRowOut] = Field(default_factory=list)
    overlap_pairs: list[TagPairOverlapOut] = Field(default_factory=list)


__all__ = [
    "CategoryEvalRunOut",
    "CategoryOut",
    "CategoryReadinessOut",
    "GenerateCategorySeedsResponse",
    "ReviewDriftSweepOut",
    "SeedReviewSummaryOut",
    "SyntheticSeedOut",
    "TagHealthRowOut",
    "TagPairOverlapOut",
    "TagsReportOut",
]
