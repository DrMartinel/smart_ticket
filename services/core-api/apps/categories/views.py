"""Category endpoints: read, create, edit, and run eval/description improvement (ADR-0049)."""

from __future__ import annotations

from uuid import UUID

from django.db.models import QuerySet
from ninja import Router

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.categories.domain.vocabulary import CategoryError, CategoryRefusal
from apps.categories.models import Category, CategoryEvalRun
from apps.categories.request_schema import (
    CategoryCreate,
    CategoryEvalRunApply,
    CategoryEvalRunCreate,
    CategoryPatch,
    GenerateSeedsIn,
    ReviewDriftSweepIn,
)
from apps.categories.response_schema import (
    CategoryEvalRunOut,
    CategoryOut,
    CategoryReadinessOut,
    GenerateCategorySeedsResponse,
    ReviewDriftSweepOut,
    TagsReportOut,
)
from apps.categories.services.categories import category_config
from apps.categories.services.eval_runs import category_eval_runs
from apps.categories.services.report import tags_report

router = Router(tags=["categories"])


@router.get("", auth=SessionAuth(), response=list[CategoryOut])
@require(Permission.CATEGORIES_READ, agent=AgentTier.READ)
def categories(request: AuthedRequest) -> QuerySet[Category]:
    return Category.objects.all()


@router.post("", auth=SessionAuth(), response={201: CategoryOut})
@require(Permission.CATEGORIES_DEFINE, agent=AgentTier.NONE)
def create_category(request: AuthedRequest, payload: CategoryCreate) -> tuple[int, Category]:
    created = category_config.create(request.auth.user, payload.model_dump(mode="json"))
    return 201, created


@router.get("/report", auth=SessionAuth(), response=TagsReportOut)
@require(Permission.CATEGORIES_READ, agent=AgentTier.READ)
def tag_health_report(request: AuthedRequest, window_days: int = 14) -> TagsReportOut:
    return tags_report.build(request.auth.user, window_days=window_days)


@router.post("/review-drift-sweep", auth=SessionAuth(), response=ReviewDriftSweepOut)
@require(Permission.CATEGORIES_DEFINE, agent=AgentTier.NONE)
def sweep_review_drift(request: AuthedRequest, payload: ReviewDriftSweepIn) -> dict[str, object]:
    if not Access.of(request.auth.user).holds(Permission.CATEGORIES_DEFINE):
        raise CategoryError(403, CategoryRefusal.NOT_ALLOWED, "only a manager sweeps review drift")
    return category_eval_runs.sweep_review_drift(
        window_days=payload.window_days,
        min_overrides=payload.min_overrides,
    )


@router.patch("/{slug}", auth=SessionAuth(), response=CategoryOut)
@require(Permission.CATEGORIES_MANAGE, agent=AgentTier.NONE)
def update_category(request: AuthedRequest, slug: str, payload: CategoryPatch) -> Category:
    return category_config.edit(
        request.auth.user, slug, payload.model_dump(mode="json", exclude_unset=True)
    )


@router.get("/{slug}/readiness", auth=SessionAuth(), response=CategoryReadinessOut)
@require(Permission.CATEGORIES_READ, agent=AgentTier.NONE)
def category_readiness(request: AuthedRequest, slug: str) -> CategoryReadinessOut:
    return category_eval_runs.readiness(slug)


@router.get("/{slug}/eval-runs", auth=SessionAuth(), response=list[CategoryEvalRunOut])
@require(Permission.CATEGORIES_READ, agent=AgentTier.NONE)
def list_eval_runs(request: AuthedRequest, slug: str) -> list[CategoryEvalRun]:
    return category_eval_runs.without_hidden_samples(
        category_eval_runs.list_runs(slug), request.auth.user
    )


@router.post("/{slug}/eval-runs", auth=SessionAuth(), response={202: CategoryEvalRunOut})
@require(Permission.CATEGORIES_DEFINE, agent=AgentTier.NONE)
def start_eval_run(
    request: AuthedRequest, slug: str, payload: CategoryEvalRunCreate
) -> tuple[int, CategoryEvalRun]:
    run = category_eval_runs.start_run(request.auth.user, slug, payload)
    return 202, run


@router.post(
    "/{slug}/eval-runs/generate-seeds",
    auth=SessionAuth(),
    response=GenerateCategorySeedsResponse,
)
@require(Permission.CATEGORIES_DEFINE, agent=AgentTier.NONE)
def generate_eval_seeds(
    request: AuthedRequest, slug: str, payload: GenerateSeedsIn
) -> GenerateCategorySeedsResponse:
    return category_eval_runs.generate_seeds(
        request.auth.user,
        slug,
        payload.count,
        max_review_rounds=payload.max_review_rounds,
    )


@router.get("/{slug}/eval-runs/{run_id}", auth=SessionAuth(), response=CategoryEvalRunOut)
@require(Permission.CATEGORIES_READ, agent=AgentTier.NONE)
def get_eval_run(request: AuthedRequest, slug: str, run_id: UUID) -> CategoryEvalRun:
    run = category_eval_runs.get_run(slug, run_id)
    return category_eval_runs.without_hidden_samples([run], request.auth.user)[0]


@router.post("/{slug}/eval-runs/{run_id}/apply", auth=SessionAuth(), response=CategoryOut)
@require(Permission.CATEGORIES_DEFINE, agent=AgentTier.NONE)
def apply_eval_run(
    request: AuthedRequest, slug: str, run_id: UUID, payload: CategoryEvalRunApply
) -> Category:
    return category_eval_runs.apply_run(request.auth.user, slug, run_id, payload)
