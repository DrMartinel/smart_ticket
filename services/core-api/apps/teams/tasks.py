"""Celery entry points for teams (F2); the work is in `services/assignment.py`."""

from __future__ import annotations

from celery import shared_task

from apps.teams.services.assignment import assignment


@shared_task
def team_sweep() -> list[tuple[str, str | None]]:
    """Beat task: gives open, triaged tickets without a team one (ADR-0064)."""
    return assignment.give_missing_teams(dry_run=False)
