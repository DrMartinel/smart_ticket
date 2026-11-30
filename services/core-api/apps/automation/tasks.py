"""The automation app's Celery tasks."""

from __future__ import annotations

from celery import shared_task

from apps.automation.services.idle import idle_timers


@shared_task(name="apps.automation.tasks.idle_sweep")
def idle_sweep() -> dict[str, int]:
    """Raises ticket.idle for the tickets past an idle timer."""
    return idle_timers.sweep()
