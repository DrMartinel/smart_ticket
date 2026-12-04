"""
Weekly drift monitoring — spec §7.2. Runs automatically (see
CELERY_BEAT_SCHEDULE) and writes an audit_log entry for each alert so
degraded calibration shows up next to every other operational event, not
in a separate dashboard nobody checks.
"""

from __future__ import annotations

from typing import Any

from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.review.models import ReviewDecision


@shared_task
def weekly_drift_check() -> dict[str, Any]:
    now = timezone.now()
    alerts: list[dict[str, Any]] = []
    th = settings.THRESHOLDS.alerts

    this_decisions = ReviewDecision.objects.filter(decided_at__gte=now - timedelta(days=7))
    last_decisions = ReviewDecision.objects.filter(
        decided_at__gte=now - timedelta(days=14), decided_at__lt=now - timedelta(days=7)
    )
    this_total, last_total = this_decisions.count(), last_decisions.count()
    if this_total and last_total:
        this_override = this_decisions.exclude(action_taken="approve").count() / this_total
        last_override = last_decisions.exclude(action_taken="approve").count() / last_total
        if abs(this_override - last_override) > th.override_rate_delta_max:
            alerts.append(
                {
                    "alert": "override_rate_delta",
                    "this_week": this_override,
                    "last_week": last_override,
                    "threshold": th.override_rate_delta_max,
                }
            )

    AuditLog.objects.record(
        "weekly_drift_check",
        actor_type="system",
        payload={"alerts": alerts, "checked_at": now.isoformat()},
    )
    return {"alerts": alerts}
