"""Category eval & reflective description-improvement runs (hybrid DB + masked seeds)."""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Literal
from uuid import UUID

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.categories.domain.vocabulary import CategoryError, CategoryRefusal
from apps.categories.models import (
    Category,
    CategoryEvalMode,
    CategoryEvalRun,
    CategoryEvalStatus,
)
from apps.categories.request_schema import CategoryEvalRunApply, CategoryEvalRunCreate
from apps.categories.response_schema import CategoryReadinessOut
from apps.categories.services.categories import category_config
from apps.review.models import ReviewDecision
from apps.teams.models import Reassignment
from apps.tickets.domain.masking import mask
from apps.tickets.models import Ticket
from apps.tickets.request_schema import TicketIn
from infrastructure.ai_engine import AIEngineUnavailable, ai_engine
from infrastructure.dtos import (
    CategoryOptimizeRequest,
    CategoryOption,
    EvalMetricsOut,
    GenerateCategorySeedsRequest,
    GenerateCategorySeedsResponse,
    LabeledMaskedCase,
    PIILevel,
)

logger = logging.getLogger(__name__)

_MAX_CASES_PER_CATEGORY = 35
_SAFE_PII_LEVELS = (PIILevel.ROUTINE.value, PIILevel.SENSITIVE.value)
_AUTO_APPLY_F1_FLOOR = 0.85


def _is_safe_to_auto_apply(
    baseline: EvalMetricsOut,
    suggested: EvalMetricsOut,
    *,
    target_slug: str,
    improved: bool,
    used_synthetic: bool,
) -> tuple[bool, str]:
    """Return whether a refined description is strictly safe for automatic promotion."""
    if used_synthetic:
        return False, "Skipped auto-apply: run used synthetic seeds."
    if not improved:
        return False, "No better description found."
    if baseline.target_f1 is None or suggested.target_f1 is None:
        return False, "Skipped auto-apply: no positive examples for target category."
    if suggested.min_f1 < _AUTO_APPLY_F1_FLOOR:
        return (
            False,
            f"Skipped auto-apply: min_f1 {suggested.min_f1:.3f} < {_AUTO_APPLY_F1_FLOOR:.2f}.",
        )
    target_better = suggested.target_f1 > baseline.target_f1 or (
        suggested.target_f1 == baseline.target_f1 and suggested.stolen_count < baseline.stolen_count
    )
    if not target_better:
        return False, "Skipped auto-apply: target category did not improve on held-out test."
    for slug, b_m in baseline.per_category.items():
        if slug == target_slug or b_m.support < 3:
            continue
        s_m = suggested.per_category.get(slug)
        if s_m is None or s_m.f1 < b_m.f1 - 1e-6:
            return False, f"Skipped auto-apply: regression on {slug!r}."
    return True, (
        f"Auto-applied safely: target_f1 {baseline.target_f1:.3f} -> {suggested.target_f1:.3f}, "
        f"min_f1 {suggested.min_f1:.3f} >= {_AUTO_APPLY_F1_FLOOR:.2f}, zero regressions."
    )


def _allocate_counts(available: int) -> tuple[int, int, int]:
    """Disjoint (train, val, test) counts for one category bucket."""
    if available <= 0:
        return 0, 0, 0
    if available == 1:
        return 0, 1, 0
    if available == 2:
        return 1, 1, 0
    # 3+ cases: split ~35% train, ~35% val, ~30% test, at least 1 each.
    n_train = max(1, round(available * 0.35))
    n_val = max(1, round(available * 0.35))
    n_test = available - n_train - n_val
    if n_test < 1:
        n_test = 1
        if n_train > n_val and n_train > 1:
            n_train -= 1
        elif n_val > 1:
            n_val -= 1
        else:
            n_train = max(0, n_train - 1)
    return n_train, n_val, n_test


def _high_trust_ticket_queryset(slugs: set[str], *, created_after: datetime | None = None):
    """Safely-masked resolved/closed tickets with no tag-changing reassignment."""
    category_reassigned = Reassignment.objects.filter(
        ticket=OuterRef("pk"),
    ).filter(
        (Q(to_category__isnull=False) & ~Q(from_category=F("to_category")))
        | (~Q(to_tags=[]) & ~Q(from_tags=F("to_tags")))
    )
    qs = (
        Ticket.objects.filter(
            pii_level__in=_SAFE_PII_LEVELS,
            status__in=("resolved", "closed"),
        )
        .filter(Q(ticket_tags__tag__slug__in=slugs) | Q(category__in=slugs))
        .filter(~Exists(category_reassigned))
        .prefetch_related("ticket_tags__tag")
        .distinct()
    )
    if created_after is not None:
        qs = qs.filter(created_at__gte=created_after)
    return qs


def _build_hybrid_dataset(
    run: CategoryEvalRun,
    active_slugs: set[str],
    *,
    per_category_cap: int = _MAX_CASES_PER_CATEGORY,
) -> tuple[
    list[LabeledMaskedCase], list[LabeledMaskedCase], list[LabeledMaskedCase], dict[str, Any]
]:
    """Collect DB tickets created/reviewed after tag creation in 3 trust tiers + seeds."""
    cutoff = run.category.created_at
    by_category: dict[str, list[LabeledMaskedCase]] = defaultdict(list)
    seen_ticket_ids: set[str] = set()
    high_trust_count = 0
    target_real_count = 0

    def _bucket_for(tags: list[str], target_slug: str) -> str:
        return target_slug if target_slug in tags else tags[0]

    # 0. Seed examples supplied by the manager belong to the target tag.
    target_slug = run.category.slug
    for idx, seed in enumerate(run.seed_examples_masked or []):
        cid = str(seed.get("id") or f"seed-{idx}")
        by_category[target_slug].append(
            LabeledMaskedCase(
                id=cid,
                subject_masked=str(seed["subject_masked"]),
                body_masked=str(seed["body_masked"]),
                category=target_slug,
                tags=[target_slug],
            )
        )

    # Tier 1: Resolved/closed tickets created since the tag existed, with zero reassignments.
    for ticket in _high_trust_ticket_queryset(active_slugs, created_after=cutoff).order_by(
        "-created_at"
    )[:1000]:
        tid = str(ticket.id)
        if tid in seen_ticket_ids:
            continue
        tags = [t for t in ticket.tag_slugs if t in active_slugs]
        if not tags:
            continue
        bucket = _bucket_for(tags, target_slug)
        if len(by_category[bucket]) >= per_category_cap:
            continue
        seen_ticket_ids.add(tid)
        high_trust_count += 1
        if target_slug in tags:
            target_real_count += 1
        by_category[bucket].append(
            LabeledMaskedCase(
                id=ticket.public_id,
                subject_masked=ticket.subject_masked,
                body_masked=ticket.body_masked,
                category=tags[0],
                tags=tags,
            )
        )

    # Tier 2: Human-reviewed tickets decided since the tag existed.
    decisions = (
        ReviewDecision.objects.select_related("review_item__ticket")
        .prefetch_related("review_item__ticket__ticket_tags__tag")
        .filter(review_item__ticket__pii_level__in=_SAFE_PII_LEVELS, decided_at__gte=cutoff)
        .order_by("-decided_at")[:500]
    )
    for dec in decisions:
        ticket = dec.review_item.ticket
        tid = str(ticket.id)
        if tid in seen_ticket_ids:
            continue
        raw_tags = (
            dec.corrected_tags
            if dec.corrected_tags
            else ([dec.corrected_category] if dec.corrected_category else ticket.tag_slugs)
        )
        tags = [t for t in raw_tags if t in active_slugs]
        if not tags:
            continue
        bucket = _bucket_for(tags, target_slug)
        if len(by_category[bucket]) >= per_category_cap:
            continue
        seen_ticket_ids.add(tid)
        if target_slug in tags:
            target_real_count += 1
        by_category[bucket].append(
            LabeledMaskedCase(
                id=ticket.public_id,
                subject_masked=ticket.subject_masked,
                body_masked=ticket.body_masked,
                category=tags[0],
                tags=tags,
            )
        )

    # Tier 3: Fallback to remaining safely-masked tickets created since the tag existed.
    recent_tickets = (
        Ticket.objects.filter(
            pii_level__in=_SAFE_PII_LEVELS,
            created_at__gte=cutoff,
        )
        .filter(Q(ticket_tags__tag__slug__in=active_slugs) | Q(category__in=active_slugs))
        .prefetch_related("ticket_tags__tag")
        .distinct()
        .order_by("-created_at")[:1000]
    )
    for ticket in recent_tickets:
        tid = str(ticket.id)
        if tid in seen_ticket_ids:
            continue
        tags = [t for t in ticket.tag_slugs if t in active_slugs]
        if not tags:
            continue
        bucket = _bucket_for(tags, target_slug)
        if len(by_category[bucket]) >= per_category_cap:
            continue
        seen_ticket_ids.add(tid)
        if target_slug in tags:
            target_real_count += 1
        by_category[bucket].append(
            LabeledMaskedCase(
                id=ticket.public_id,
                subject_masked=ticket.subject_masked,
                body_masked=ticket.body_masked,
                category=tags[0],
                tags=tags,
            )
        )

    rng = random.Random(42)
    train_cases: list[LabeledMaskedCase] = []
    val_cases: list[LabeledMaskedCase] = []
    test_cases: list[LabeledMaskedCase] = []

    for slug in sorted(by_category):
        cases = list(by_category[slug])
        rng.shuffle(cases)
        n_train, n_val, n_test = _allocate_counts(len(cases))
        train_cases.extend(cases[:n_train])
        val_cases.extend(cases[n_train : n_train + n_val])
        test_cases.extend(cases[n_train + n_val : n_train + n_val + n_test])

    counts: dict[str, Any] = {
        "dataset_source": "hybrid",
        "cutoff_at": cutoff.isoformat(),
        "train": len(train_cases),
        "val": len(val_cases),
        "test": len(test_cases),
        "seeds": len(run.seed_examples_masked or []),
        "high_trust_real_tickets": high_trust_count,
        "target_real_tickets": target_real_count,
        "categories_represented": len(by_category),
    }
    return train_cases, val_cases, test_cases, counts


def _build_synthetic_only_dataset(
    run: CategoryEvalRun,
    categories: list[CategoryOption],
    name_by_slug: dict[str, str],
) -> tuple[
    list[LabeledMaskedCase],
    list[LabeledMaskedCase],
    list[LabeledMaskedCase],
    dict[str, Any],
    int,
    float,
]:
    """Build train/val/test splits purely from reviewed synthetic tickets (zero DB tickets)."""
    by_category: dict[str, list[LabeledMaskedCase]] = defaultdict(list)
    target_slug = run.category.slug
    for idx, seed in enumerate(run.seed_examples_masked or [], start=1):
        cid = str(seed.get("id") or f"seed-{idx}")
        by_category[target_slug].append(
            LabeledMaskedCase(
                id=cid,
                subject_masked=str(seed["subject_masked"]),
                body_masked=str(seed["body_masked"]),
                category=target_slug,
            )
        )

    extra_llm_calls = 0
    extra_cost_usd = 0.0
    for cat in categories:
        if cat.slug == target_slug:
            continue
        others = [c for c in categories if c.slug != cat.slug]
        gen = ai_engine.generate_category_seeds(
            GenerateCategorySeedsRequest(
                target_slug=cat.slug,
                target_name=name_by_slug.get(cat.slug, cat.slug),
                target_description=cat.description,
                other_categories=others,
                count=4,
                max_review_rounds=1,
            )
        )
        extra_llm_calls += gen.llm_calls
        extra_cost_usd += gen.cost_usd
        for idx, ex in enumerate(gen.examples, start=1):
            by_category[cat.slug].append(
                LabeledMaskedCase(
                    id=f"synth-{cat.slug}-{idx}",
                    subject_masked=ex.subject,
                    body_masked=ex.body,
                    category=cat.slug,
                )
            )

    rng = random.Random(42)
    train_cases: list[LabeledMaskedCase] = []
    val_cases: list[LabeledMaskedCase] = []
    test_cases: list[LabeledMaskedCase] = []
    for slug in sorted(by_category):
        bucket = list(by_category[slug])
        rng.shuffle(bucket)
        n_train, n_val, n_test = _allocate_counts(len(bucket))
        train_cases.extend(bucket[:n_train])
        val_cases.extend(bucket[n_train : n_train + n_val])
        test_cases.extend(bucket[n_train + n_val : n_train + n_val + n_test])

    counts: dict[str, Any] = {
        "dataset_source": "synthetic_only",
        "train": len(train_cases),
        "val": len(val_cases),
        "test": len(test_cases),
        "seeds": len(run.seed_examples_masked or []),
        "synthetic_seeds": sum(len(v) for v in by_category.values()),
        "categories_represented": len(by_category),
    }
    return train_cases, val_cases, test_cases, counts, extra_llm_calls, extra_cost_usd


class CategoryEvalRunService:
    """Schedules, executes, inspects, and applies category eval/improvement runs."""

    def list_runs(self, slug: str) -> list[CategoryEvalRun]:
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")
        return list(
            CategoryEvalRun.objects.select_related("category").filter(category=category)[:20]
        )

    def readiness(self, slug: str) -> CategoryReadinessOut:
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")

        min_real = 5
        cutoff = category.created_at
        high_trust = _high_trust_ticket_queryset({slug}, created_after=cutoff).count()
        reviewed_ticket_ids: set[Any] = set()
        for dec in (
            ReviewDecision.objects.select_related("review_item__ticket")
            .prefetch_related("review_item__ticket__ticket_tags__tag")
            .filter(
                review_item__ticket__pii_level__in=_SAFE_PII_LEVELS,
                decided_at__gte=cutoff,
            )
        ):
            dec_tags = (
                dec.corrected_tags
                if dec.corrected_tags
                else (
                    [dec.corrected_category]
                    if dec.corrected_category
                    else dec.review_item.ticket.tag_slugs
                )
            )
            if slug in dec_tags:
                reviewed_ticket_ids.add(dec.review_item.ticket_id)
        reviewed = len(reviewed_ticket_ids)
        total_real = (
            Ticket.objects.filter(
                pii_level__in=_SAFE_PII_LEVELS,
                created_at__gte=cutoff,
            )
            .filter(Q(ticket_tags__tag__slug=slug) | Q(category=slug))
            .distinct()
            .count()
        )

        has_real_eval_passed = False
        real_runs = CategoryEvalRun.objects.filter(
            category=category,
            status__in=[CategoryEvalStatus.COMPLETED.value, CategoryEvalStatus.APPLIED.value],
        ).order_by("-created_at")[:20]
        for r in real_runs:
            ds = r.dataset_counts or {}
            if (
                ds.get("dataset_source") == "synthetic_only"
                or int(ds.get("synthetic_seeds") or 0) > 0
            ):
                continue
            metrics = r.suggested_metrics or r.baseline_metrics or {}
            t_f1 = metrics.get("target_f1")
            m_f1 = metrics.get("min_f1")
            if (
                t_f1 is not None
                and m_f1 is not None
                and float(t_f1) >= 0.85
                and float(m_f1) >= 0.85
            ):
                has_real_eval_passed = True
                break

        stage: Literal["day0_synthetic", "shadow_validation", "live_monitored"]
        rec_source: Literal["synthetic_only", "hybrid"]
        if category.is_routable:
            stage = "live_monitored"
            rec_source = "hybrid"
            next_step = (
                "Live auto-routing enabled. Review drift is monitored via human overrides; "
                "re-run Hybrid eval whenever scope changes."
            )
        elif total_real < min_real:
            stage = "day0_synthetic"
            rec_source = "synthetic_only"
            next_step = (
                f"Stage 1 (Day 0): Only {total_real}/{min_real} real tickets exist. Generate QA-reviewed "
                "synthetic tickets to refine 'What it covers', then Apply in Shadow Mode."
            )
        elif not has_real_eval_passed:
            stage = "shadow_validation"
            rec_source = "hybrid"
            next_step = (
                f"Stage 2 (Shadow validation): {total_real} real tickets collected ({high_trust} high-trust closed). "
                "Run Hybrid Eval & Improve on real traffic before enabling auto-routing."
            )
        else:
            stage = "shadow_validation"
            rec_source = "hybrid"
            next_step = (
                f"Ready to promote: real-traffic eval passed (F1 >= 0.85 across {total_real} real tickets). "
                "Apply & Enable Auto-Routing."
            )

        return CategoryReadinessOut(
            slug=slug,
            stage=stage,
            recommended_dataset_source=rec_source,
            high_trust_ticket_count=high_trust,
            reviewed_ticket_count=reviewed,
            total_real_tickets=total_real,
            min_real_tickets_for_hybrid=min_real,
            is_routable=category.is_routable,
            has_real_eval_passed=has_real_eval_passed,
            next_step=next_step,
        )

    def get_run(self, slug: str, run_id: UUID) -> CategoryEvalRun:
        run = (
            CategoryEvalRun.objects.select_related("category")
            .filter(id=run_id, category__slug=slug)
            .first()
        )
        if run is None:
            raise CategoryError(
                404, CategoryRefusal.EVAL_RUN_NOT_FOUND, f"no eval run {run_id} for {slug!r}"
            )
        return run

    def without_hidden_samples(
        self, runs: list[CategoryEvalRun], reader: User
    ) -> list[CategoryEvalRun]:
        """`runs`, unsaved, with only the misclassified samples `reader` may read (ADR-0068), and no
        diagnosis."""
        samples: list[list[dict[str, Any]]] = []
        for run in runs:
            candidates = [c for r in run.rounds or [] for c in r.get("candidates", [])]
            for candidate in candidates:
                candidate["diagnosis"] = ""
            metrics = [run.baseline_metrics, run.suggested_metrics]
            metrics += [c.get("val_metrics") for c in candidates]
            samples += [m["sample_misclassifications"] for m in metrics if m]
        hidden = Ticket.objects.hidden_from(reader, {s["id"] for rows in samples for s in rows})
        for rows in samples:
            rows[:] = [s for s in rows if s["id"] not in hidden]
        return runs

    def generate_seeds(
        self, actor: User, slug: str, count: int, *, max_review_rounds: int = 2
    ) -> GenerateCategorySeedsResponse:
        if not Access.of(actor).holds(Permission.CATEGORIES_DEFINE):
            raise CategoryError(
                403,
                CategoryRefusal.NOT_ALLOWED,
                "only a manager generates synthetic seed tickets",
            )
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")
        others = [
            CategoryOption(slug=c.slug, description=c.description)
            for c in Category.objects.for_triage()
            if c.slug != slug
        ]
        return ai_engine.generate_category_seeds(
            GenerateCategorySeedsRequest(
                target_slug=category.slug,
                target_name=category.name,
                target_description=category.description,
                other_categories=others,
                count=count,
                max_review_rounds=max_review_rounds,
            )
        )

    def start_run(self, actor: User, slug: str, payload: CategoryEvalRunCreate) -> CategoryEvalRun:
        if not Access.of(actor).holds(Permission.CATEGORIES_DEFINE):
            raise CategoryError(
                403,
                CategoryRefusal.NOT_ALLOWED,
                "only a manager runs category evaluations",
            )
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")

        masked_seeds: list[dict[str, str]] = []
        ner_max_share = settings.THRESHOLDS.masking.ner_max_share
        for idx, ex in enumerate(payload.seed_examples, start=1):
            masked = async_to_sync(mask)(TicketIn(subject=ex.subject, body=ex.body), ner_max_share)
            if masked.pii_level in (PIILevel.CRITICAL, PIILevel.MASK_FAILED):
                raise CategoryError(
                    422,
                    CategoryRefusal.INSUFFICIENT_DATA,
                    f"seed example #{idx} contains critical PII or failed masking",
                )
            masked_seeds.append(
                {
                    "id": f"seed-{idx}",
                    "subject_masked": masked.subject_masked,
                    "body_masked": masked.body_masked,
                }
            )

        config_meta = {
            "dataset_source": payload.dataset_source,
            "rounds": payload.rounds,
            "candidates_per_round": payload.candidates_per_round,
            "max_description_chars": payload.max_description_chars,
            "auto_generate_seeds": payload.auto_generate_seeds,
            "synthetic_seed_count": payload.synthetic_seed_count,
        }
        with transaction.atomic():
            run = CategoryEvalRun.objects.create(
                category=category,
                requested_by=actor,
                trigger="manual",
                auto_apply_if_safe=False,
                status=CategoryEvalStatus.PENDING.value,
                mode=payload.mode,
                initial_description=category.description,
                seed_examples_masked=masked_seeds,
                dataset_counts={"config": config_meta},
            )
            run_id_str = str(run.id)
            from apps.categories.tasks import run_category_eval_task

            transaction.on_commit(lambda: run_category_eval_task.delay(run_id_str))
        return run

    def execute_run(self, run_id: str) -> CategoryEvalRun:
        run = CategoryEvalRun.objects.select_related("category").get(pk=run_id)
        cfg = (run.dataset_counts or {}).get("config") or {}
        run.status = CategoryEvalStatus.RUNNING.value
        run.save(update_fields=["status"])

        try:
            active = list(Category.objects.for_triage())
            by_slug = {
                c.slug: CategoryOption(slug=c.slug, description=c.description) for c in active
            }
            name_by_slug = {c.slug: c.name for c in active}
            by_slug.setdefault(
                run.category.slug,
                CategoryOption(slug=run.category.slug, description=run.initial_description),
            )
            name_by_slug.setdefault(run.category.slug, run.category.name)
            categories = [by_slug[k] for k in sorted(by_slug)]

            dataset_source = str(cfg.get("dataset_source") or "hybrid")
            synthetic_generated = 0
            seed_review_summary: dict[str, Any] | None = None
            extra_llm_calls = 0
            extra_cost_usd = 0.0

            need_target_seeds = not run.seed_examples_masked and (
                dataset_source == "synthetic_only"
                or (
                    bool(cfg.get("auto_generate_seeds"))
                    and Ticket.objects.filter(pii_level__in=_SAFE_PII_LEVELS)
                    .filter(
                        Q(ticket_tags__tag__slug=run.category.slug) | Q(category=run.category.slug)
                    )
                    .distinct()
                    .count()
                    < 3
                )
            )
            if need_target_seeds:
                others = [c for c in categories if c.slug != run.category.slug]
                gen = ai_engine.generate_category_seeds(
                    GenerateCategorySeedsRequest(
                        target_slug=run.category.slug,
                        target_name=run.category.name,
                        target_description=run.initial_description,
                        other_categories=others,
                        count=int(cfg.get("synthetic_seed_count", 16)),
                        max_review_rounds=2,
                    )
                )
                extra_llm_calls += gen.llm_calls
                extra_cost_usd += gen.cost_usd
                if gen.review_summary is not None:
                    seed_review_summary = gen.review_summary.model_dump(mode="json")
                run.seed_examples_masked = [
                    {
                        "id": f"synth-{idx}",
                        "subject_masked": ex.subject,
                        "body_masked": ex.body,
                    }
                    for idx, ex in enumerate(gen.examples, start=1)
                ]
                synthetic_generated = len(run.seed_examples_masked)
                run.save(update_fields=["seed_examples_masked"])

            if dataset_source == "synthetic_only":
                (
                    train_cases,
                    val_cases,
                    test_cases,
                    counts,
                    neighbor_calls,
                    neighbor_cost,
                ) = _build_synthetic_only_dataset(run, categories, name_by_slug)
                extra_llm_calls += neighbor_calls
                extra_cost_usd += neighbor_cost
            else:
                train_cases, val_cases, test_cases, counts = _build_hybrid_dataset(
                    run, set(by_slug)
                )
                if synthetic_generated:
                    counts["synthetic_seeds"] = synthetic_generated

            if seed_review_summary is not None:
                counts["seed_review_summary"] = seed_review_summary

            if not val_cases:
                run.status = CategoryEvalStatus.FAILED.value
                run.error_message = "No labeled tickets available to evaluate."
                run.dataset_counts = counts
                run.completed_at = timezone.now()
                run.save(
                    update_fields=[
                        "status",
                        "error_message",
                        "dataset_counts",
                        "completed_at",
                    ]
                )
                return run

            req = CategoryOptimizeRequest(
                target_slug=run.category.slug,
                initial_description=run.initial_description,
                categories=categories,
                min_confidence=settings.THRESHOLDS.classification.min_confidence,
                min_tag_score=settings.THRESHOLDS.classification.min_tag_score,
                max_tags=settings.THRESHOLDS.classification.max_tags,
                train_cases=train_cases,
                val_cases=val_cases,
                test_cases=test_cases,
                mode=CategoryEvalMode(run.mode).value,  # type: ignore[arg-type]
                rounds=int(cfg.get("rounds", 2)),
                candidates_per_round=int(cfg.get("candidates_per_round", 2)),
                max_description_chars=int(cfg.get("max_description_chars", 1000)),
            )
            res = ai_engine.optimize_category_description(req)

            run.effective_mode = res.mode
            run.suggested_description = res.suggested_description
            run.improved = res.improved
            run.baseline_metrics = res.baseline_metrics.model_dump(mode="json")
            run.suggested_metrics = res.suggested_metrics.model_dump(mode="json")
            run.rounds = [r.model_dump(mode="json") for r in res.rounds]
            run.dataset_counts = counts
            run.jev_calls = res.jev_calls
            run.llm_calls = res.llm_calls + extra_llm_calls
            run.cost_usd = res.cost_usd + extra_cost_usd
            run.completed_at = timezone.now()
            run.status = CategoryEvalStatus.COMPLETED.value

            if run.auto_apply_if_safe:
                is_safe, reason = _is_safe_to_auto_apply(
                    res.baseline_metrics,
                    res.suggested_metrics,
                    target_slug=run.category.slug,
                    improved=res.improved,
                    used_synthetic=bool(counts.get("synthetic_seeds")),
                )
                run.auto_apply_reason = reason
                if is_safe and run.suggested_description.strip():
                    with transaction.atomic():
                        cat = Category.objects.select_for_update().get(pk=run.category_id)
                        before = category_config.snapshot(cat)
                        cat.description = run.suggested_description
                        cat.version = F("version") + 1
                        cat.save(update_fields=["description", "version", "updated_at"])
                        cat.refresh_from_db()
                        run.status = CategoryEvalStatus.APPLIED.value
                        run.auto_applied = True
                        run.applied_at = timezone.now()
                        run.save()
                        AuditLog.objects.record(
                            "category_auto_fixed",
                            actor_type="system",
                            actor_id=None,
                            payload={
                                "category": cat.slug,
                                "eval_run_id": str(run.id),
                                "reason": reason,
                                "before": before,
                                "after": category_config.snapshot(cat),
                            },
                        )
                    return run

            run.save()
        except (AIEngineUnavailable, Exception) as exc:
            logger.exception("category eval run %s failed", run_id)
            run.status = CategoryEvalStatus.FAILED.value
            run.error_message = str(exc)[:1000]
            run.completed_at = timezone.now()
            run.save(update_fields=["status", "error_message", "completed_at"])
        return run

    def sweep_review_drift(
        self, *, window_days: int = 14, min_overrides: int = 5, cooldown_hours: int = 24
    ) -> dict[str, Any]:
        """Detect categories with frequent human review overrides and trigger auto-fix runs."""
        now = timezone.now()
        cutoff = now - timedelta(days=window_days)
        cooldown_cutoff = now - timedelta(hours=cooldown_hours)

        active_cats = {c.slug: c for c in Category.objects.active()}
        override_counts: dict[str, int] = defaultdict(int)

        decisions = (
            ReviewDecision.objects.select_related("review_item__ticket", "review_item__ai_run")
            .prefetch_related("review_item__ticket__ticket_tags__tag")
            .filter(decided_at__gte=cutoff)
            .filter(
                Q(category_verdict="wrong")
                | Q(corrected_category__isnull=False)
                | Q(corrected_tags__isnull=False)
            )
        )
        for dec in decisions:
            ai_run = dec.review_item.ai_run
            predicted_tags: list[str] = []
            if ai_run is not None:
                cls_sig = (ai_run.trust_signals or {}).get("classification") or {}
                raw_tags = cls_sig.get("tags") or []
                predicted_tags = [
                    str(item.get("slug"))
                    for item in raw_tags
                    if isinstance(item, dict) and item.get("slug")
                ]
                if not predicted_tags and cls_sig.get("category_choice"):
                    predicted_tags = [str(cls_sig["category_choice"])]
            corrected_tags = (
                [str(t) for t in dec.corrected_tags if t]
                if dec.corrected_tags
                else ([dec.corrected_category] if dec.corrected_category else [])
            )
            if (
                corrected_tags
                and predicted_tags
                and corrected_tags == predicted_tags
                and dec.category_verdict != "wrong"
            ):
                continue

            counted_any = False
            for slug in (
                set(corrected_tags) ^ set(predicted_tags)
                if (corrected_tags and predicted_tags)
                else set(corrected_tags) | set(predicted_tags)
            ):
                if slug in active_cats:
                    override_counts[slug] += 1
                    counted_any = True
            if not counted_any and dec.category_verdict == "wrong":
                for t_slug in dec.review_item.ticket.tag_slugs:
                    if t_slug in active_cats:
                        override_counts[t_slug] += 1

        triggered_slugs: list[str] = []
        skipped_slugs: list[str] = []

        for slug in sorted(override_counts):
            if override_counts[slug] < min_overrides:
                continue
            cat = active_cats[slug]
            has_inflight = CategoryEvalRun.objects.filter(
                category=cat,
                status__in=[CategoryEvalStatus.PENDING.value, CategoryEvalStatus.RUNNING.value],
            ).exists()
            has_recent_loop = CategoryEvalRun.objects.filter(
                category=cat,
                trigger="review_loop",
                created_at__gte=cooldown_cutoff,
            ).exists()
            if has_inflight or has_recent_loop:
                skipped_slugs.append(slug)
                continue

            with transaction.atomic():
                run = CategoryEvalRun.objects.create(
                    category=cat,
                    requested_by=None,
                    trigger="review_loop",
                    auto_apply_if_safe=True,
                    status=CategoryEvalStatus.PENDING.value,
                    mode=CategoryEvalMode.EVAL_AND_IMPROVE.value,
                    initial_description=cat.description,
                    seed_examples_masked=[],
                    dataset_counts={
                        "config": {
                            "rounds": 2,
                            "candidates_per_round": 2,
                            "max_description_chars": 1000,
                            "auto_generate_seeds": False,
                            "synthetic_seed_count": 16,
                        }
                    },
                )
                run_id_str = str(run.id)
                from apps.categories.tasks import run_category_eval_task

                transaction.on_commit(partial(run_category_eval_task.delay, run_id_str))
            triggered_slugs.append(slug)

        return {
            "triggered_slugs": triggered_slugs,
            "skipped_slugs": skipped_slugs,
            "override_counts": dict(sorted(override_counts.items())),
        }

    def apply_run(
        self, actor: User, slug: str, run_id: UUID, payload: CategoryEvalRunApply
    ) -> Category:
        if not Access.of(actor).holds(Permission.CATEGORIES_DEFINE):
            raise CategoryError(
                403,
                CategoryRefusal.NOT_ALLOWED,
                "only a manager applies category eval results",
            )
        reason = payload.reason.strip()
        if not reason:
            raise CategoryError(
                422, CategoryRefusal.REASON_REQUIRED, "say why the eval result is applied"
            )

        with transaction.atomic():
            run = (
                CategoryEvalRun.objects.select_related("category")
                .select_for_update()
                .filter(id=run_id, category__slug=slug)
                .first()
            )
            if run is None:
                raise CategoryError(
                    404, CategoryRefusal.EVAL_RUN_NOT_FOUND, f"no eval run {run_id} for {slug!r}"
                )
            if run.status != CategoryEvalStatus.COMPLETED.value:
                raise CategoryError(
                    409,
                    CategoryRefusal.EVAL_RUN_NOT_READY,
                    f"eval run is {run.status}, expected completed",
                )

            edit_data: dict[str, Any] = {"reason": reason}
            if payload.use_suggested and run.suggested_description.strip():
                edit_data["description"] = run.suggested_description
            if payload.enable_routing:
                edit_data["is_routable"] = True

            updated = category_config.edit(actor, slug, edit_data)
            now: datetime = timezone.now()
            run.status = CategoryEvalStatus.APPLIED.value
            run.applied_at = now
            run.applied_by = actor
            run.save(update_fields=["status", "applied_at", "applied_by"])

            AuditLog.objects.record(
                "category_eval_applied",
                actor_type="human",
                actor_id=actor.id,
                payload={
                    "category": slug,
                    "eval_run_id": str(run.id),
                    "use_suggested": payload.use_suggested,
                    "enable_routing": payload.enable_routing,
                    "reason": reason,
                },
            )
        return updated


category_eval_runs = CategoryEvalRunService()
