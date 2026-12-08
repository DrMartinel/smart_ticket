"""The cues each ticket category carries as its baseline, and a manager's changes to them."""

from __future__ import annotations

from collections.abc import Sequence
import logging
from typing import Any

from django.db import transaction

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.categories.domain.vocabulary import CategoryError, CategoryRefusal
from apps.categories.models import Category
from apps.infra.domain.cues import (
    BASELINE_DESCRIPTIONS,
    BASELINE_LABELS,
    BASELINE_OFFERED,
    SOURCES,
    TEMPLATE_SUMMARIES,
    baseline_templates_of,
)
from apps.infra.models import CategoryCueTemplate

logger = logging.getLogger(__name__)


class CueProfiles:
    """Reads and replaces the templates a category carries (ADR-0074)."""

    def catalog(self) -> dict[str, Any]:
        """The templates a category may carry, and the ones each category carries now."""
        carried: dict[str, list[str]] = {c.slug: [] for c in Category.objects.all()}
        for row in CategoryCueTemplate.objects.select_related("category"):
            if row.template in BASELINE_OFFERED:
                carried[row.category.slug].append(row.template)
        return {
            "offered": [
                {
                    "template": t,
                    "label": BASELINE_LABELS[t],
                    "description": BASELINE_DESCRIPTIONS[t],
                    "includes": [
                        {
                            "template": sub.value,
                            "source": SOURCES[sub][0],
                            "topic": SOURCES[sub][1],
                            "summary": TEMPLATE_SUMMARIES[sub],
                        }
                        for sub in baseline_templates_of(t)
                    ],
                }
                for t in BASELINE_OFFERED
            ],
            "categories": [{"slug": s, "templates": t} for s, t in carried.items()],
        }

    def baseline(self, slug: str | None) -> frozenset[str]:
        """The templates `slug` carries; one the code no longer offers is skipped."""
        if slug is None:
            return frozenset()
        return self.baseline_many([slug])

    def baseline_many(self, slugs: Sequence[str]) -> frozenset[str]:
        """Deduplicated union of cue templates carried across all matched `slugs`."""
        cleaned = [s for s in slugs if s]
        if not cleaned:
            return frozenset()
        names = list(
            CategoryCueTemplate.objects.filter(category__slug__in=cleaned)
            .order_by("sort_order", "template")
            .values_list("template", flat=True)
        )
        kept = {n for n in names if n in BASELINE_OFFERED}
        for name in set(names) - kept:
            logger.warning("infra: tags %s carry unknown cue template %r", cleaned, name)
        return frozenset(kept)

    def replace(self, actor: User, slug: str, templates: list[str], reason: str) -> list[str]:
        """Makes `templates` the ones `slug` carries and audits the change with `reason`."""
        reason = reason.strip()
        if not reason:
            raise CategoryError(
                422, CategoryRefusal.REASON_REQUIRED, "say why the category's cues change"
            )
        unknown = sorted(set(templates) - set(BASELINE_OFFERED))
        if unknown:
            raise CategoryError(
                422,
                CategoryRefusal.UNKNOWN_CUE_TEMPLATE,
                f"a category cannot carry {', '.join(unknown)}",
            )
        ordered = sorted(set(templates), key=BASELINE_OFFERED.index)
        with transaction.atomic():
            category = Category.objects.select_for_update().filter(slug=slug).first()
            if category is None:
                raise CategoryError(
                    404, CategoryRefusal.CATEGORY_NOT_FOUND, f"no category {slug!r}"
                )
            before = sorted(
                CategoryCueTemplate.objects.filter(category=category).values_list(
                    "template", flat=True
                )
            )
            CategoryCueTemplate.objects.filter(category=category).delete()
            CategoryCueTemplate.objects.bulk_create(
                CategoryCueTemplate(category=category, template=t, sort_order=i)
                for i, t in enumerate(ordered)
            )
            AuditLog.objects.record(
                "category_cues_changed",
                actor_type="human",
                actor_id=actor.id,
                payload={
                    "category": slug,
                    "reason": reason,
                    "before": before,
                    "after": ordered,
                },
            )
        return ordered


cue_profiles = CueProfiles()
