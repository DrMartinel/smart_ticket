"""Schemas for batch classification, reflective tag-description optimization, and synthetic seed generation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ai_engine.graph.ticket import CategoryOption


class ClassifyBatchItem(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    subject_masked: str
    body_masked: str
    page_title: str | None = None


class ClassifyBatchRequest(BaseModel):
    categories: list[CategoryOption] = Field(min_length=1)
    items: list[ClassifyBatchItem] = Field(min_length=1, max_length=500)

    @field_validator("categories")
    @classmethod
    def _one_option_per_slug(cls, categories: list[CategoryOption]) -> list[CategoryOption]:
        slugs = [c.slug for c in categories]
        if len(set(slugs)) != len(slugs):
            raise ValueError(f"a category is sent twice: {slugs}")
        return categories


class ClassifyBatchResult(BaseModel):
    id: str
    category: str
    confidence: float
    probabilities: dict[str, float]


class ClassifyBatchResponse(BaseModel):
    results: list[ClassifyBatchResult]
    jev_calls: int = 0


class LabeledMaskedCase(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    subject_masked: str
    body_masked: str
    category: str = Field(default="", max_length=20)
    tags: list[str] = Field(default_factory=list)
    page_title: str | None = None

    @model_validator(mode="after")
    def _sync_tags_and_category(self) -> LabeledMaskedCase:
        cleaned = [t.strip() for t in self.tags if t and t.strip()]
        if not cleaned and self.category:
            cleaned = [self.category.strip()]
        if not cleaned:
            raise ValueError("LabeledMaskedCase requires at least one tag or category")
        self.tags = list(dict.fromkeys(cleaned))
        if not self.category:
            self.category = self.tags[0]
        return self


class CategoryOptimizeRequest(BaseModel):
    target_slug: str = Field(min_length=1, max_length=20)
    initial_description: str = Field(min_length=1, max_length=2000)
    categories: list[CategoryOption] = Field(min_length=1)
    min_confidence: float = Field(ge=0, le=1)
    min_tag_score: float = Field(ge=0, le=1)
    max_tags: int = Field(ge=1)
    train_cases: list[LabeledMaskedCase] = Field(default_factory=list)
    val_cases: list[LabeledMaskedCase] = Field(min_length=1)
    test_cases: list[LabeledMaskedCase] = Field(default_factory=list)
    mode: Literal["eval_and_improve", "eval_only", "test_wording"] = "eval_and_improve"
    # The person's own wording, scored beside `initial_description` in `test_wording` mode.
    candidate_description: str = Field(default="", max_length=2000)
    rounds: int = Field(default=2, ge=1, le=5)
    candidates_per_round: int = Field(default=2, ge=1, le=4)
    max_description_chars: int = Field(default=1000, ge=100, le=2000)

    @field_validator("categories")
    @classmethod
    def _unique_category_slugs(cls, categories: list[CategoryOption]) -> list[CategoryOption]:
        slugs = [c.slug for c in categories]
        if len(set(slugs)) != len(slugs):
            raise ValueError(f"a category is sent twice: {slugs}")
        return categories

    @model_validator(mode="after")
    def _wording_to_test(self) -> CategoryOptimizeRequest:
        if self.mode == "test_wording" and not self.candidate_description.strip():
            raise ValueError("test_wording needs a candidate_description")
        return self


class CategoryMetricsOut(BaseModel):
    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int
    support: int


class SampleMisclassificationOut(BaseModel):
    id: str
    subject_masked: str
    truth: str
    predicted: str
    confidence: float


class EvalMetricsOut(BaseModel):
    target_f1: float | None = None
    min_f1: float
    macro_f1: float
    micro_f1: float = 0.0
    stolen_count: int
    missed_count: int
    border_overlap_count: int = 0
    border_overlap_pairs: dict[str, int] = Field(default_factory=dict)
    mean_truth_prob: float
    above_threshold_rate: float
    per_category: dict[str, CategoryMetricsOut]
    sample_misclassifications: list[SampleMisclassificationOut] = Field(default_factory=list)


class OptimizeCandidateOut(BaseModel):
    round_index: int
    candidate_index: int
    diagnosis: str
    description: str
    accepted: bool
    skipped_reason: str | None = None
    val_score: float | None = None
    val_metrics: EvalMetricsOut | None = None


class OptimizeRoundOut(BaseModel):
    round_index: int
    candidates: list[OptimizeCandidateOut]
    best_val_score: float


class CategoryOptimizeResponse(BaseModel):
    target_slug: str
    mode: Literal["eval_and_improve", "eval_only", "regression_only", "test_wording"]
    initial_description: str
    suggested_description: str
    improved: bool
    baseline_metrics: EvalMetricsOut
    suggested_metrics: EvalMetricsOut
    # Tickets only the suggested description tags correctly, and only the initial one.
    fixed: list[SampleMisclassificationOut] = Field(default_factory=list)
    broken: list[SampleMisclassificationOut] = Field(default_factory=list)
    rounds: list[OptimizeRoundOut] = Field(default_factory=list)
    jev_calls: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0


class GenerateCategorySeedsRequest(BaseModel):
    target_slug: str = Field(min_length=1, max_length=20)
    target_name: str = Field(min_length=1, max_length=100)
    target_description: str = Field(min_length=1, max_length=2000)
    other_categories: list[CategoryOption] = Field(default_factory=list)
    count: int = Field(default=16, ge=3, le=20)
    max_review_rounds: int = Field(default=2, ge=0, le=3)


class SyntheticSeedOut(BaseModel):
    subject: str
    body: str
    difficulty: Literal["clear", "borderline"] = "clear"
    review_status: Literal["passed", "auto_fixed", "needs_review"] = "passed"
    review_note: str = ""


class SeedReviewSummaryOut(BaseModel):
    total_generated: int
    passed_first_try: int
    auto_fixed: int
    rejected_and_replaced: int
    review_rounds: int


class GenerateCategorySeedsResponse(BaseModel):
    examples: list[SyntheticSeedOut]
    review_summary: SeedReviewSummaryOut | None = None
    llm_calls: int = 1
    cost_usd: float = 0.0
