"""Category eval & reflective description-improvement runs (hybrid DB + masked seeds)."""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Literal
from uuid import UUID

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import Department, User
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
from apps.tickets.models import AiRun, Ticket
from apps.tickets.request_schema import TicketIn
from infrastructure.ai_engine import ai_engine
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
_NEIGHBOR_SEEDS = 4
_SAFE_PII_LEVELS = (PIILevel.ROUTINE.value, PIILevel.SENSITIVE.value)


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
    floor = settings.THRESHOLDS.tag_tuning.ready_f1
    if suggested.min_f1 < floor:
        return (
            False,
            f"Skipped auto-apply: min_f1 {suggested.min_f1:.3f} < {floor:.2f}.",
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
        f"min_f1 {suggested.min_f1:.3f} >= {floor:.2f}, zero regressions."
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


def _faulty_ai_tags() -> Q:
    """AI runs of the classifier ADR-0080 replaced."""
    tuning = settings.THRESHOLDS.tag_tuning
    return Q(created_at__gte=tuning.faulty_tags_from, created_at__lt=tuning.faulty_tags_until)


def _trusted_tickets() -> QuerySet[Ticket]:
    """Safely-masked tickets, without the faulty classifier's tags no person confirmed."""
    faulty = AiRun.objects.filter(_faulty_ai_tags(), ticket=OuterRef("pk"))
    confirmed = ReviewDecision.objects.filter(review_item__ticket=OuterRef("pk")).filter(
        Q(category_verdict="correct")
        | Q(corrected_category__isnull=False)
        | Q(corrected_tags__isnull=False)
    )
    retagged = Reassignment.objects.filter(ticket=OuterRef("pk"), to_category__isnull=False)
    return Ticket.objects.filter(pii_level__in=_SAFE_PII_LEVELS).filter(
        ~Exists(faulty) | Exists(confirmed) | Exists(retagged)
    )


def _high_trust_ticket_queryset(slugs: set[str], *, created_after: datetime | None = None):
    """Safely-masked resolved/closed tickets with no tag-changing reassignment."""
    category_reassigned = Reassignment.objects.filter(
        ticket=OuterRef("pk"),
    ).filter(
        (Q(to_category__isnull=False) & ~Q(from_category=F("to_category")))
        | (~Q(to_tags=[]) & ~Q(from_tags=F("to_tags")))
    )
    qs = (
        _trusted_tickets()
        .filter(status__in=("resolved", "closed"))
        .filter(Q(ticket_tags__tag__slug__in=slugs) | Q(category__in=slugs))
        .filter(~Exists(category_reassigned))
        .prefetch_related("ticket_tags__tag")
        .distinct()
    )
    if created_after is not None:
        qs = qs.filter(created_at__gte=created_after)
    return qs


def _ticket_cases(
    run: CategoryEvalRun,
    active_slugs: set[str],
    *,
    per_category_cap: int = _MAX_CASES_PER_CATEGORY,
) -> tuple[dict[str, list[LabeledMaskedCase]], dict[str, Any]]:
    """The seeds and the tickets created or reviewed since the tag existed, by category, in 3
    trust tiers, and the run's counts."""
    cutoff = run.category.created_at
    by_category = _seed_cases(run)
    seen_ticket_ids: set[str] = set()
    high_trust_count = 0
    target_real_count = 0

    def _bucket_for(tags: list[str], target_slug: str) -> str:
        return target_slug if target_slug in tags else tags[0]

    target_slug = run.category.slug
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
        .filter(review_item__ticket__in=_trusted_tickets(), decided_at__gte=cutoff)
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
        _trusted_tickets()
        .filter(created_at__gte=cutoff)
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

    counts: dict[str, Any] = {
        "dataset_source": "hybrid",
        "cutoff_at": cutoff.isoformat(),
        "high_trust_real_tickets": high_trust_count,
        "target_real_tickets": target_real_count,
    }
    return by_category, counts


def _seed_cases(run: CategoryEvalRun) -> dict[str, list[LabeledMaskedCase]]:
    """The run's seed examples, under its own tag."""
    slug = run.category.slug
    by_category: dict[str, list[LabeledMaskedCase]] = defaultdict(list)
    for idx, seed in enumerate(run.seed_examples_masked or [], start=1):
        by_category[slug].append(
            LabeledMaskedCase(
                id=str(seed.get("id") or f"seed-{idx}"),
                subject_masked=str(seed["subject_masked"]),
                body_masked=str(seed["body_masked"]),
                category=slug,
                tags=[slug],
            )
        )
    return by_category


def _shortage(by_category: dict[str, list[LabeledMaskedCase]], slug: str) -> tuple[int, int]:
    """How many more tickets of `slug`, and of other tags, an evaluation needs."""
    tuning = settings.THRESHOLDS.tag_tuning
    target = len(by_category.get(slug, []))
    others = sum(len(cases) for key, cases in by_category.items() if key != slug)
    return max(0, tuning.min_target_cases - target), max(0, tuning.min_other_cases - others)


def _split(
    by_category: dict[str, list[LabeledMaskedCase]],
) -> tuple[list[LabeledMaskedCase], list[LabeledMaskedCase], list[LabeledMaskedCase]]:
    """Disjoint train, validation and test cases, split within each category."""
    rng = random.Random(42)
    train: list[LabeledMaskedCase] = []
    val: list[LabeledMaskedCase] = []
    test: list[LabeledMaskedCase] = []
    for slug in sorted(by_category):
        cases = list(by_category[slug])
        rng.shuffle(cases)
        n_train, n_val, n_test = _allocate_counts(len(cases))
        train.extend(cases[:n_train])
        val.extend(cases[n_train : n_train + n_val])
        test.extend(cases[n_train + n_val : n_train + n_val + n_test])
    return train, val, test


def _wording_cases(
    by_category: dict[str, list[LabeledMaskedCase]], slug: str
) -> list[LabeledMaskedCase]:
    """The tickets a wording test scores: at most half of them the tag's own."""
    limit = settings.THRESHOLDS.tag_tuning.max_wording_cases
    rng = random.Random(42)
    target = list(by_category.get(slug, []))
    others = [c for key in sorted(by_category) if key != slug for c in by_category[key]]
    rng.shuffle(target)
    rng.shuffle(others)
    kept = target[: limit // 2]
    return kept + others[: limit - len(kept)]


@dataclass
class _MadeUp:
    """The made-up tickets one run asked for, and what they cost."""

    tickets: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0
    review_summary: dict[str, Any] | None = None

    def generate(self, request: GenerateCategorySeedsRequest) -> GenerateCategorySeedsResponse:
        reply = ai_engine.generate_category_seeds(request)
        self.tickets += len(reply.examples)
        self.llm_calls += reply.llm_calls
        self.cost_usd += reply.cost_usd
        return reply

    def fill(
        self,
        run: CategoryEvalRun,
        by_category: dict[str, list[LabeledMaskedCase]],
        categories: list[CategoryOption],
        name_by_slug: dict[str, str],
        count: int,
    ) -> None:
        """Adds made-up tickets to `by_category` where an evaluation has too few."""
        slug = run.category.slug
        target_short, others_short = _shortage(by_category, slug)
        for cat in categories:
            is_target = cat.slug == slug
            if not (target_short if is_target else others_short):
                continue
            reply = self.generate(
                GenerateCategorySeedsRequest(
                    target_slug=cat.slug,
                    target_name=name_by_slug[cat.slug],
                    target_description=cat.description,
                    other_categories=[c for c in categories if c.slug != cat.slug],
                    count=count if is_target else _NEIGHBOR_SEEDS,
                    max_review_rounds=2 if is_target else 1,
                )
            )
            if is_target and reply.review_summary is not None:
                self.review_summary = reply.review_summary.model_dump(mode="json")
            for idx, example in enumerate(reply.examples, start=1):
                by_category[cat.slug].append(
                    LabeledMaskedCase(
                        id=f"synth-{cat.slug}-{idx}",
                        subject_masked=example.subject,
                        body_masked=example.body,
                        category=cat.slug,
                    )
                )


class _TooFewTickets(Exception):
    def __init__(self, by_category: dict[str, list[LabeledMaskedCase]], slug: str) -> None:
        tuning = settings.THRESHOLDS.tag_tuning
        target = len(by_category.get(slug, []))
        others = sum(map(len, by_category.values())) - target
        super().__init__(
            f"Too few test tickets: {target} of {tuning.min_target_cases} with this tag, "
            f"{others} of {tuning.min_other_cases} with other tags."
        )


class CategoryEvalRunService:
    """Schedules, executes, inspects, and applies category eval/improvement runs."""

    def list_runs(self, slug: str) -> list[CategoryEvalRun]:
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")
        return list(
            CategoryEvalRun.objects.without_wording_tests()
            .select_related("category")
            .filter(category=category)[:20]
        )

    def readiness(self, slug: str) -> CategoryReadinessOut:
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            raise CategoryError(404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}")

        min_real = settings.THRESHOLDS.tag_tuning.min_target_cases
        cutoff = category.created_at
        high_trust = _high_trust_ticket_queryset({slug}, created_after=cutoff).count()
        reviewed_ticket_ids: set[Any] = set()
        for dec in (
            ReviewDecision.objects.select_related("review_item__ticket")
            .prefetch_related("review_item__ticket__ticket_tags__tag")
            .filter(
                review_item__ticket__in=_trusted_tickets(),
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
            _trusted_tickets()
            .filter(created_at__gte=cutoff)
            .filter(Q(ticket_tags__tag__slug=slug) | Q(category=slug))
            .distinct()
            .count()
        )

        passing = self.passing_run(category)
        team = Department.objects.owning(slug)

        stage: Literal["day0_synthetic", "shadow_validation", "ready", "live_monitored"]
        rec_source: Literal["synthetic_only", "hybrid"] = (
            "hybrid" if category.is_routable or total_real >= min_real else "synthetic_only"
        )
        if category.is_routable:
            stage = "live_monitored"
            next_step = (
                "Tickets go straight to the owning team. Evaluate again when its scope changes."
            )
        elif passing is not None:
            stage = "ready"
            next_step = (
                "The current description passed its evaluation. It can go live."
                if team
                else "The current description passed its evaluation. Give the tag an owning team first."
            )
        elif total_real < min_real:
            stage = "day0_synthetic"
            next_step = "Few tickets carry this tag yet, so it is evaluated on made-up ones."
        else:
            stage = "shadow_validation"
            next_step = "Enough tickets carry this tag. Evaluate the description on them."

        return CategoryReadinessOut(
            slug=slug,
            stage=stage,
            recommended_dataset_source=rec_source,
            high_trust_ticket_count=high_trust,
            reviewed_ticket_count=reviewed,
            total_real_tickets=total_real,
            min_real_tickets_for_hybrid=min_real,
            is_routable=category.is_routable,
            has_eval_passed=passing is not None,
            passed_on_synthetic=passing is not None and passing.used_synthetic(),
            owning_team=team.name if team else None,
            next_step=next_step,
        )

    def passing_run(self, category: Category) -> CategoryEvalRun | None:
        """The newest run that scored the tag's current description, if it passed."""
        floor = settings.THRESHOLDS.tag_tuning.ready_f1
        runs = CategoryEvalRun.objects.finished().without_wording_tests()
        for run in runs.filter(category=category)[:20]:
            metrics = run.scored(category.description)
            if metrics is None:
                continue
            f1 = metrics.get("target_f1")
            return run if f1 is not None and min(f1, metrics["min_f1"]) >= floor else None
        return None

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
            samples += [run.fixed, run.broken]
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
                suggested_description=payload.wording,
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

            made_up = _MadeUp()
            is_wording = run.mode == CategoryEvalMode.TEST_WORDING.value
            cases = self.earlier_wording_cases(run, set(by_slug)) if is_wording else []
            if cases:
                counts: dict[str, Any] = {"dataset_source": "earlier_test"}
            else:
                if cfg.get("dataset_source") == "synthetic_only":
                    by_category, counts = _seed_cases(run), {"dataset_source": "synthetic_only"}
                else:
                    by_category, counts = _ticket_cases(run, set(by_slug))
                if (
                    is_wording
                    or cfg.get("auto_generate_seeds")
                    or cfg.get("dataset_source") == "synthetic_only"
                ):
                    made_up.fill(
                        run,
                        by_category,
                        categories,
                        name_by_slug,
                        int(cfg.get("synthetic_seed_count", 16)),
                    )
                if any(_shortage(by_category, run.category.slug)):
                    raise _TooFewTickets(by_category, run.category.slug)
                cases = _wording_cases(by_category, run.category.slug)
                counts["categories_represented"] = len(by_category)
            train_cases, val_cases, test_cases = (
                ([], cases, cases) if is_wording else _split(by_category)
            )
            counts |= {
                "train": len(train_cases),
                "val": len(val_cases),
                "test": len(test_cases),
                "seeds": len(run.seed_examples_masked or []),
                "synthetic_seeds": sum(
                    c.id.startswith(("synth-", "seed-"))
                    for c in {c.id: c for c in (*train_cases, *val_cases, *test_cases)}.values()
                ),
            }
            if made_up.review_summary is not None:
                counts["seed_review_summary"] = made_up.review_summary

            req = CategoryOptimizeRequest(
                target_slug=run.category.slug,
                initial_description=run.initial_description,
                candidate_description=run.suggested_description if is_wording else "",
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
            run.fixed = [s.model_dump(mode="json") for s in res.fixed]
            run.broken = [s.model_dump(mode="json") for s in res.broken]
            run.test_cases = [c.model_dump(mode="json") for c in cases]
            run.rounds = [r.model_dump(mode="json") for r in res.rounds]
            run.dataset_counts = counts
            run.jev_calls = res.jev_calls
            run.llm_calls = res.llm_calls + made_up.llm_calls
            run.cost_usd = res.cost_usd + made_up.cost_usd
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
        except Exception as exc:
            if not isinstance(exc, _TooFewTickets):
                logger.exception("category eval run %s failed", run_id)
            run.status = CategoryEvalStatus.FAILED.value
            run.error_message = str(exc)[:1000]
            run.completed_at = timezone.now()
            run.save(update_fields=["status", "error_message", "completed_at"])
        return run

    def earlier_wording_cases(
        self, run: CategoryEvalRun, active_slugs: set[str]
    ) -> list[LabeledMaskedCase]:
        """The tag's last test tickets, or none when too few still carry an active tag."""
        last = (
            CategoryEvalRun.objects.filter(category=run.category)
            .exclude(test_cases=[])
            .order_by("-created_at")
            .first()
        )
        if last is None:
            return []
        by_category: dict[str, list[LabeledMaskedCase]] = defaultdict(list)
        slug = run.category.slug
        for stored in last.test_cases:
            case = LabeledMaskedCase.model_validate(stored)
            if active_slugs.issuperset(case.tags):
                by_category[slug if slug in case.tags else case.category].append(case)
        if any(_shortage(by_category, slug)):
            return []
        return [case for cases in by_category.values() for case in cases]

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
            .exclude(review_item__ai_run__in=AiRun.objects.filter(_faulty_ai_tags()))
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

            if run.mode == CategoryEvalMode.TEST_WORDING.value or (
                payload.use_suggested and not run.improved
            ):
                raise CategoryError(
                    409,
                    CategoryRefusal.EVAL_NOT_IMPROVED,
                    "the run found no better description to apply",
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
