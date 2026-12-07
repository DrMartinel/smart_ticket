"""Celery task for executing asynchronous category eval/improvement runs."""

from __future__ import annotations

from celery import shared_task


@shared_task(name="categories.run_eval", max_retries=0)
def run_category_eval_task(run_id: str) -> None:
    from apps.categories.services.eval_runs import category_eval_runs

    category_eval_runs.execute_run(run_id)


@shared_task(name="categories.review_drift_sweep", max_retries=0)
def review_drift_sweep_task() -> None:
    from apps.categories.services.eval_runs import category_eval_runs

    category_eval_runs.sweep_review_drift()
