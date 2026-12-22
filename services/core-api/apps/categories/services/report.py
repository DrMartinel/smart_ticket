"""Tags Health & Overlap Report service: per-tag drift, overrides, co-firing, and fuzzy border pairs."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any

from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.categories.models import Category, CategoryEvalRun, CategoryEvalStatus
from apps.categories.response_schema import TagHealthRowOut, TagPairOverlapOut, TagsReportOut
from apps.review.models import ReviewDecision
from apps.teams.models import Reassignment
from apps.tickets.domain.router import Branch
from apps.tickets.models import Ticket


class TagsReportService:
    """Computes live tag health, override friction, and pairwise border overlap over a window."""

    def build(self, reader: User, *, window_days: int = 14) -> TagsReportOut:
        """The report over the window, its sample tickets only those `reader` may read."""
        days = max(1, min(90, int(window_days)))
        now = timezone.now()
        cutoff = now - timedelta(days=days)

        all_tags = list(Category.objects.all().order_by("sort_order", "slug"))
        by_slug = {t.slug: t for t in all_tags}

        # 1. Load tickets in window with their attached tags + latest routing decision.
        tickets = list(
            Ticket.objects.filter(created_at__gte=cutoff)
            .prefetch_related("ticket_tags__tag", "routing_decisions")
            .order_by("-created_at")[:5000]
        )

        total_tickets = len(tickets)
        multi_tag_tickets = 0

        tag_total: dict[str, int] = defaultdict(int)
        tag_primary: dict[str, int] = defaultdict(int)
        tag_cofire: dict[str, int] = defaultdict(int)
        tag_hitl: dict[str, int] = defaultdict(int)
        tag_overrides: dict[str, int] = defaultdict(int)

        pair_cofire: dict[tuple[str, str], int] = defaultdict(int)
        pair_a_to_b: dict[tuple[str, str], int] = defaultdict(int)
        pair_b_to_a: dict[tuple[str, str], int] = defaultdict(int)
        pair_samples: dict[tuple[str, str], list[str]] = defaultdict(list)

        def _add_sample(pair: tuple[str, str], public_id: str) -> None:
            samples = pair_samples[pair]
            if public_id not in samples and len(samples) < 5:
                samples.append(public_id)

        for ticket in tickets:
            slugs = [s for s in ticket.tag_slugs if s in by_slug]
            if not slugs:
                continue
            if len(slugs) >= 2:
                multi_tag_tickets += 1
            latest_decision = max(
                ticket.routing_decisions.all(),
                key=lambda d: d.decided_at,
                default=None,
            )
            is_hitl = latest_decision is not None and latest_decision.branch == Branch.HITL.value

            tag_primary[slugs[0]] += 1
            for s in slugs:
                tag_total[s] += 1
                if len(slugs) >= 2:
                    tag_cofire[s] += 1
                if is_hitl:
                    tag_hitl[s] += 1

            for i in range(len(slugs)):
                for j in range(i + 1, len(slugs)):
                    a, b = sorted((slugs[i], slugs[j]))
                    pair = (a, b)
                    pair_cofire[pair] += 1
                    _add_sample(pair, ticket.public_id)

        # 2. Manual reassignments in window that changed tags/category.
        reassignments = (
            Reassignment.objects.select_related("ticket")
            .filter(created_at__gte=cutoff)
            .order_by("-created_at")[:2000]
        )
        for r in reassignments:
            from_list = [
                str(s) for s in (r.from_tags or ([r.from_category] if r.from_category else [])) if s
            ]
            to_list = [
                str(s) for s in (r.to_tags or ([r.to_category] if r.to_category else [])) if s
            ]
            if not from_list and not to_list:
                continue
            if from_list == to_list:
                continue
            for s in (
                set(from_list) ^ set(to_list)
                if (from_list and to_list)
                else set(from_list) | set(to_list)
            ):
                if s in by_slug:
                    tag_overrides[s] += 1
            from_primary = from_list[0] if from_list else None
            to_primary = to_list[0] if to_list else None
            if (
                from_primary
                and to_primary
                and from_primary != to_primary
                and from_primary in by_slug
                and to_primary in by_slug
            ):
                a, b = sorted((from_primary, to_primary))
                pair = (a, b)
                if from_primary == a:
                    pair_a_to_b[pair] += 1
                else:
                    pair_b_to_a[pair] += 1
                _add_sample(pair, r.ticket.public_id)

        # 3. Review decisions in window with tag overrides / wrong verdict.
        decisions = (
            ReviewDecision.objects.select_related("review_item__ticket", "review_item__ai_run")
            .prefetch_related("review_item__ticket__ticket_tags__tag")
            .filter(decided_at__gte=cutoff)
            .filter(
                Q(category_verdict="wrong")
                | Q(corrected_category__isnull=False)
                | Q(corrected_tags__isnull=False)
            )
            .order_by("-decided_at")[:2000]
        )
        for dec in decisions:
            ticket = dec.review_item.ticket
            ai_run = dec.review_item.ai_run
            predicted_list: list[str] = []
            if ai_run is not None:
                cls_sig = (ai_run.trust_signals or {}).get("classification") or {}
                for item in cls_sig.get("tags") or []:
                    if isinstance(item, dict) and item.get("slug"):
                        predicted_list.append(str(item["slug"]))
                if not predicted_list and cls_sig.get("category_choice"):
                    predicted_list = [str(cls_sig["category_choice"])]
            corrected_list = [
                str(s)
                for s in (
                    dec.corrected_tags
                    or ([dec.corrected_category] if dec.corrected_category else [])
                )
                if s
            ]
            if (
                corrected_list
                and predicted_list
                and corrected_list == predicted_list
                and dec.category_verdict != "wrong"
            ):
                continue

            changed = (
                set(corrected_list) ^ set(predicted_list)
                if (corrected_list and predicted_list)
                else set(corrected_list) | set(predicted_list)
            )
            if not changed and dec.category_verdict == "wrong":
                changed = set(ticket.tag_slugs)
            for s in changed:
                if s in by_slug:
                    tag_overrides[s] += 1

            pred_p = predicted_list[0] if predicted_list else None
            corr_p = corrected_list[0] if corrected_list else None
            if pred_p and corr_p and pred_p != corr_p and pred_p in by_slug and corr_p in by_slug:
                a, b = sorted((pred_p, corr_p))
                pair = (a, b)
                if pred_p == a:
                    pair_a_to_b[pair] += 1
                else:
                    pair_b_to_a[pair] += 1
                _add_sample(pair, ticket.public_id)

        # 4. Latest eval run metrics per tag.
        latest_eval_by_slug: dict[str, dict[str, Any]] = {}
        eval_runs = (
            CategoryEvalRun.objects.select_related("category")
            .filter(
                status__in=[CategoryEvalStatus.COMPLETED.value, CategoryEvalStatus.APPLIED.value]
            )
            .order_by("-created_at")[:200]
        )
        for run in eval_runs:
            slug = run.category.slug
            if slug in latest_eval_by_slug:
                continue
            metrics = run.suggested_metrics or run.baseline_metrics or {}
            latest_eval_by_slug[slug] = {
                "f1": metrics.get("target_f1"),
                "border_overlaps": int(metrics.get("border_overlap_count") or 0),
            }

        tag_rows: list[TagHealthRowOut] = []
        for tag in all_tags:
            slug = tag.slug
            vol = tag_total[slug]
            ov = tag_overrides[slug]
            cf = tag_cofire[slug]
            hitl = tag_hitl[slug]
            ov_rate = (ov / vol) if vol else 0.0
            cf_rate = (cf / vol) if vol else 0.0
            hitl_rate = (hitl / vol) if vol else 0.0
            ev = latest_eval_by_slug.get(slug) or {}
            latest_f1 = float(ev["f1"]) if ev.get("f1") is not None else None
            latest_overlaps = int(ev.get("border_overlaps") or 0)

            if (
                ov >= 5
                or (vol >= 5 and ov_rate >= 0.20)
                or (latest_f1 is not None and latest_f1 < 0.75)
            ):
                drift_status = "drift"
            elif ov >= 2 or (vol >= 3 and cf_rate >= 0.35) or latest_overlaps >= 3:
                drift_status = "watch"
            else:
                drift_status = "healthy"

            tag_rows.append(
                TagHealthRowOut(
                    slug=slug,
                    name=tag.name,
                    is_routable=tag.is_routable,
                    is_security=tag.is_security,
                    total_tickets=vol,
                    primary_tickets=tag_primary[slug],
                    override_count=ov,
                    override_rate=round(ov_rate, 4),
                    co_firing_count=cf,
                    co_firing_rate=round(cf_rate, 4),
                    hitl_count=hitl,
                    hitl_rate=round(hitl_rate, 4),
                    latest_eval_f1=latest_f1,
                    latest_border_overlaps=latest_overlaps,
                    drift_status=drift_status,  # type: ignore[arg-type]
                )
            )

        all_pairs = set(pair_cofire) | set(pair_a_to_b) | set(pair_b_to_a)
        hidden = Ticket.objects.hidden_from(
            reader, {public_id for ids in pair_samples.values() for public_id in ids}
        )
        overlap_rows: list[TagPairOverlapOut] = []
        for a, b in all_pairs:
            cf_c = pair_cofire[(a, b)]
            ab_c = pair_a_to_b[(a, b)]
            ba_c = pair_b_to_a[(a, b)]
            total_friction = cf_c + ab_c + ba_c
            if total_friction <= 0:
                continue
            overlap_rows.append(
                TagPairOverlapOut(
                    tag_a=a,
                    tag_b=b,
                    co_fire_count=cf_c,
                    override_a_to_b=ab_c,
                    override_b_to_a=ba_c,
                    total_friction=total_friction,
                    sample_ticket_ids=[i for i in pair_samples[(a, b)] if i not in hidden],
                )
            )
        overlap_rows.sort(key=lambda r: (-r.total_friction, r.tag_a, r.tag_b))

        return TagsReportOut(
            window_days=days,
            generated_at=now,
            total_tickets=total_tickets,
            multi_tag_rate=round(multi_tag_tickets / total_tickets, 4) if total_tickets else 0.0,
            tags=tag_rows,
            overlap_pairs=overlap_rows[:30],
        )


tags_report = TagsReportService()
