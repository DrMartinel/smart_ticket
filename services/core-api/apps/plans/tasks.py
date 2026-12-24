"""Celery entry points for runbook plans (F23); the work is in `services/`."""

from __future__ import annotations

import uuid

from celery import shared_task


@shared_task(name="plans.consider", max_retries=0)
def consider(run_id: str) -> None:
    from apps.plans.services.intentions import intentions

    intentions.consider(uuid.UUID(run_id))


@shared_task(name="plans.check_goal", max_retries=0)
def check_goal(intention_id: str) -> None:
    from apps.plans.services.intentions import intentions

    intentions.check_goal(uuid.UUID(intention_id))


@shared_task(name="plans.goal_sweep", max_retries=0)
def goal_sweep() -> int:
    from apps.plans.models import PlanLoopRun
    from apps.plans.services.intentions import intentions
    from apps.plans.services.plans import plans

    late = PlanLoopRun.objects.fail_overdue()
    return late + intentions.sweep() + plans.pause_failing() + plans.tell_progress()


@shared_task(name="plans.run_loop", max_retries=0)
def run_loop(run_id: str) -> None:
    from apps.plans.services.loop import plan_loops

    plan_loops.execute(uuid.UUID(run_id))
