"""
Celery entry points for the ticket lifecycle. The work lives in
`services/engine.py`.
"""

from __future__ import annotations

import uuid

from celery import shared_task

from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.domain.vocabulary import Phase


@shared_task
def run_phase(transfer_id: str, phase: str) -> None:
    lifecycle.run_phase(uuid.UUID(transfer_id), Phase(phase))


@shared_task
def run_event_actions(run_ids: list[str]) -> None:
    lifecycle.run_events(run_ids)


@shared_task
def watchdog() -> dict[str, int]:
    """Beat task: fails stalled runs, re-queues lost work, unlocks tickets."""
    return lifecycle.sweep()


@shared_task
def idle_sweep() -> dict[str, int]:
    """Beat task: raises `ticket.idle` for tickets past active workflow idle timers."""
    from apps.lifecycle.services.idle import idle_timers

    return idle_timers.sweep()
