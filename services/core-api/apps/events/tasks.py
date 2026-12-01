"""Celery tasks for after-commit event dispatch and domain_events retention purge (F19)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from celery import shared_task
from django.conf import settings
from django.db import DatabaseError

from apps.events.services.bus import event_bus

logger = logging.getLogger(__name__)


@shared_task(name="events.dispatch", bind=True)
def dispatch(self: Any, event_id: str) -> bool:
    """Dispatches after-commit subscribers for `event_id`, retrying transient DB failures."""
    max_attempts = settings.THRESHOLDS.events.dispatch_attempts
    try:
        return event_bus.dispatch(uuid.UUID(event_id))
    except DatabaseError as exc:
        retries = getattr(self.request, "retries", 0)
        if retries + 1 < max_attempts:
            countdown = min(
                settings.LIFECYCLE_RETRY_BACKOFF_BASE_SEC * (2**retries),
                settings.LIFECYCLE_RETRY_BACKOFF_MAX_SEC,
            )
            raise self.retry(exc=exc, countdown=countdown, max_retries=max_attempts - 1) from exc
        logger.exception("events.dispatch: exhausted retries for %s", event_id)
        event_bus.audit_dispatch_failed(event_id, exc)
        raise


@shared_task(name="events.purge")
def purge() -> int:
    """Deletes domain_events older than `events.retention_days`."""
    return event_bus.purge()
