"""Ticket tags (formerly categories): the set a ticket's tags come from, and what each one means (ADR-0049)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import QuerySet

from apps.categories.domain.vocabulary import CategoryError, CategoryRefusal
from apps.core.models import BaseModel


class CategoryQuerySet(QuerySet["Category"]):
    def active(self) -> CategoryQuerySet:
        """The tags a ticket may be given now, in display order."""
        return self.filter(is_active=True).order_by("sort_order", "slug")

    def for_triage(self) -> CategoryQuerySet:
        """The active tags in slug order, as Jev is offered them (ADR-0049)."""
        return self.active().order_by("slug")

    def is_security(self, slug: str | None) -> bool:
        """Whether `slug` names a security tag, active or not."""
        return slug is not None and self.filter(slug=slug, is_security=True).exists()

    def any_security(self, slugs: Iterable[str]) -> bool:
        """Whether any slug in `slugs` names a security tag, active or not."""
        cleaned = [s for s in slugs if s]
        return bool(cleaned) and self.filter(slug__in=cleaned, is_security=True).exists()

    def private_slugs(self) -> CategoryQuerySet:
        """The slugs of the private tags, active or not (ADR-0068)."""
        return self.filter(is_private=True).values_list("slug", flat=True)  # type: ignore[return-value]

    def any_private(self, slugs: Iterable[str]) -> bool:
        """Whether any slug in `slugs` names a private tag, active or not."""
        cleaned = [s for s in slugs if s]
        return bool(cleaned) and self.filter(slug__in=cleaned, is_private=True).exists()

    def require(self, slug: str) -> Category:
        """The active tag `slug`; refuses one that is unknown or inactive."""
        tag = self.active().filter(slug=slug).first()
        if tag is None:
            raise CategoryError(
                422, CategoryRefusal.UNKNOWN_CATEGORY, f"no active category {slug!r}"
            )
        return tag

    def require_many(self, slugs: Sequence[str]) -> list[Category]:
        """Validate and return active `Category` (`Tag`) objects preserving input order."""
        if not slugs:
            return []
        by_slug = {t.slug: t for t in self.active().filter(slug__in=list(slugs))}
        out: list[Category] = []
        for slug in slugs:
            tag = by_slug.get(slug)
            if tag is None:
                raise CategoryError(
                    422, CategoryRefusal.UNKNOWN_CATEGORY, f"no active category {slug!r}"
                )
            out.append(tag)
        return out


class Category(BaseModel):
    """One ticket tag (db table `ticket_categories`)."""

    slug = models.SlugField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField()
    is_active = models.BooleanField(default=True)
    is_security = models.BooleanField(default=False)
    is_routable = models.BooleanField(default=True)
    is_private = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = CategoryQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "ticket_categories"
        ordering = ["sort_order", "slug"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(description__regex=r"^\s*$"),
                name="ck_ticket_categories_description_not_blank",
            ),
        ]

    def __str__(self) -> str:
        return self.slug


class CategoryEvalStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    APPLIED = "applied", "Applied"


class CategoryEvalMode(models.TextChoices):
    EVAL_AND_IMPROVE = "eval_and_improve", "Eval & Improve"
    EVAL_ONLY = "eval_only", "Eval Only"
    TEST_WORDING = "test_wording", "Test Wording"


class CategoryEvalRunQuerySet(QuerySet["CategoryEvalRun"]):
    def finished(self) -> CategoryEvalRunQuerySet:
        """The runs that scored a description, newest first."""
        return self.filter(
            status__in=[CategoryEvalStatus.COMPLETED.value, CategoryEvalStatus.APPLIED.value]
        ).order_by("-created_at")

    def without_wording_tests(self) -> CategoryEvalRunQuerySet:
        return self.exclude(mode=CategoryEvalMode.TEST_WORDING.value)


class CategoryEvalRun(BaseModel):
    """One offline-style evaluation & optional reflective refinement run for a tag."""

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="eval_runs")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    trigger = models.CharField(max_length=20, default="manual")
    auto_apply_if_safe = models.BooleanField(default=False)
    auto_applied = models.BooleanField(default=False)
    auto_apply_reason = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=20, choices=CategoryEvalStatus.choices, default=CategoryEvalStatus.PENDING
    )
    mode = models.CharField(
        max_length=20, choices=CategoryEvalMode.choices, default=CategoryEvalMode.EVAL_AND_IMPROVE
    )
    effective_mode = models.CharField(max_length=20, blank=True, default="")
    initial_description = models.TextField()
    suggested_description = models.TextField(blank=True, default="")
    seed_examples_masked = models.JSONField(default=list)
    baseline_metrics = models.JSONField(null=True, blank=True)
    suggested_metrics = models.JSONField(null=True, blank=True)
    # Tickets only the suggested description tags correctly, and only the initial one.
    fixed = models.JSONField(default=list)
    broken = models.JSONField(default=list)
    # The masked tickets the tag's next wording test scores again.
    test_cases = models.JSONField(default=list)
    rounds = models.JSONField(default=list)
    improved = models.BooleanField(default=False)
    dataset_counts = models.JSONField(default=dict)
    jev_calls = models.PositiveIntegerField(default=0)
    llm_calls = models.PositiveIntegerField(default=0)
    cost_usd = models.FloatField(default=0.0)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    applied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    objects = CategoryEvalRunQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "category_eval_runs"
        ordering = ["-created_at"]

    def scored(self, description: str) -> dict[str, Any] | None:
        """The metrics this run gave `description`, or None if it didn't score it."""
        if description == self.suggested_description and self.suggested_metrics:
            return self.suggested_metrics
        if description == self.initial_description and self.baseline_metrics:
            return self.baseline_metrics
        return None

    def used_synthetic(self) -> bool:
        counts = self.dataset_counts or {}
        return counts.get("dataset_source") == "synthetic_only" or bool(
            counts.get("synthetic_seeds")
        )


# Tag aliases for the Categories -> Tags evolution.
TagQuerySet = CategoryQuerySet
Tag = Category
TagEvalStatus = CategoryEvalStatus
TagEvalMode = CategoryEvalMode
TagEvalRun = CategoryEvalRun
