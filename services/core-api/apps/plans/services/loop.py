"""The offline loop: harvest resolved tickets, split them, have ai-engine draft a context from
training cases, lint and replay it, keep a revision only when validation improves, or ties while
training improves, and stop at the round cap or the first round without gain; the result is a
suggestion, a draft version once a person uses it (BR-F23-12)."""

from __future__ import annotations

import json
import logging
import uuid
from collections import Counter
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.itsm_mock.models import Runbook
from apps.plans.domain.beliefs import BELIEFS, ResourceBeliefs
from apps.plans.domain.predicates import OPS, is_by_hand, lint, meaning_of, parse
from apps.plans.domain.replay import Case, Score, fire, impacts, score, split
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    Goal,
    LoopChoice,
    LoopState,
    LoopStop,
    PlanError,
    PlanRefusal,
    PlanState,
    Split,
)
from apps.plans.models import Plan, PlanLoopRun
from apps.plans.services.history import history
from apps.plans.services.plans import plans
from infrastructure.ai_engine import AIEngineUnavailable, ai_engine
from infrastructure.dtos import PlanBeliefOption, PlanDraftRequest, PlanFailure, PlanSuccess

logger = logging.getLogger(__name__)

GOAL_MEANING = {
    Goal.SERVER_RUNNING: (
        "A server the requester's ticket is about is SHUTOFF and should be running; the plan "
        "starts it. Code already requires server.status SHUTOFF, a danger verdict, no fault, the "
        "host up and a server the reporter named or picked, so the context only adds what must "
        "also hold for starting it to be the right fix."
    ),
    Goal.SERVER_RECOVERED: (
        "A server the requester's ticket is about is in ERROR and should be running; the plan "
        "hard reboots it. Code already requires server.status ERROR, a danger verdict, the host "
        "up and a server the reporter named or picked, so the context only adds what must also "
        "hold for rebooting it to be the right fix."
    ),
}

# The reason a suggested version carries.
SUGGESTED = "Suggested from past tickets"


class PlanLoops:
    """Starts and runs the offline loop."""

    def start(
        self,
        code: str,
        goal: Goal,
        runbook_code: str,
        base_context: Any,
        actor: User,
        version: int | None = None,
    ) -> PlanLoopRun:
        """Queues a loop run for the existing plan `code`, from `version` when one is named."""
        base_plan = None if version is None else plans.version(code, version)
        if base_plan is not None:
            runbook_code, base_context = base_plan.runbook.code, base_plan.context
        runbook = plans.check(goal, runbook_code, base_context)
        latest = Plan.objects.latest_of(code)
        if latest is None:
            raise PlanError(404, PlanRefusal.NOT_FOUND, "no such plan")
        if latest.goal != goal.value:
            raise PlanError(409, PlanRefusal.EXISTS, "the plan has another goal")
        return self.queue(code, goal, runbook, base_context, base_plan, actor)

    def draft(self, runbook_code: str, actor: User) -> PlanLoopRun:
        """Queues the loop that drafts a runbook's first plan from the tickets it fixed; refuses
        one with a plan, or with too few such tickets."""
        found = next(((g, r) for g, r in plans.automatable() if r.code == runbook_code), None)
        if found is None:
            raise PlanError(422, PlanRefusal.RUNBOOK_INVALID, "no plan can run this runbook")
        goal, runbook = found
        code = runbook.code.removeprefix("RB-").replace("-", "_").lower()
        ready = plans.readiness_of(goal, runbook)
        if ready.has_plan or Plan.objects.filter(code=code).exists():
            raise PlanError(409, PlanRefusal.EXISTS, "this runbook already has a plan")
        if not ready.can_draft:
            raise PlanError(
                409,
                PlanRefusal.FEW_RUNS,
                f"it fixed {ready.runs} of the {ready.runs_needed} tickets a draft needs",
            )
        return self.queue(code, goal, runbook, [], None, actor)

    @staticmethod
    def queue(
        code: str,
        goal: Goal,
        runbook: Runbook,
        base_context: Any,
        base_plan: Plan | None,
        actor: User,
    ) -> PlanLoopRun:
        """A queued run for plan `code`; refuses one while another is queued or running."""
        with transaction.atomic():
            unfinished = PlanLoopRun.objects.select_for_update().filter(
                code=code, state__in=[LoopState.QUEUED.value, LoopState.RUNNING.value]
            )
            unfinished.fail_overdue()
            if unfinished.exists():
                raise PlanError(
                    409,
                    PlanRefusal.LOOP_RUNNING,
                    "a run for this plan is not finished: wait for it",
                )
            run = PlanLoopRun.objects.create(
                code=code,
                goal=goal.value,
                runbook=runbook,
                base_context=base_context,
                base_plan=base_plan,
                requested_by=actor,
            )
            from apps.plans import tasks

            run_id = str(run.id)
            transaction.on_commit(lambda: tasks.run_loop.delay(run_id), robust=True)
        return run

    def execute(self, run_id: uuid.UUID) -> None:
        """Runs a queued loop once, unless it waited too long; a run that raises is failed, never
        left running."""
        PlanLoopRun.objects.filter(pk=run_id).fail_overdue()
        updated = PlanLoopRun.objects.filter(pk=run_id, state=LoopState.QUEUED.value).update(
            state=LoopState.RUNNING.value
        )
        if not updated:
            return
        run = PlanLoopRun.objects.select_related("runbook", "requested_by").get(pk=run_id)
        try:
            self.rounds(run, history.cases(run.runbook))
        except Exception as e:  # noqa: BLE001 — a failed loop drafts nothing
            logger.exception("plans: loop run %s failed", run.id)
            PlanLoopRun.objects.filter(pk=run.pk, state=LoopState.RUNNING.value).update(
                state=LoopState.FAILED.value, error=type(e).__name__, finished_at=timezone.now()
            )

    def rounds(self, run: PlanLoopRun, cases: list[Case]) -> None:
        """The loop itself, over `cases`; the holdout is never read here."""
        caps = settings.THRESHOLDS.plans
        bounds, goal = caps.bounds, Goal(run.goal)
        parts = split(cases, caps.holdout_fraction, caps.validation_fraction)
        train, validation = parts[Split.TRAIN], parts[Split.VALIDATION]
        run.dataset_counts = {s.value: len(c) for s, c in parts.items()}
        developed = train + validation
        best = list(run.base_context)
        spec = self.spec(run, best)
        run.source_tickets = [c.ticket for c in developed if c.is_reachable(spec)]
        best_train, best_val = score(spec, train, bounds), score(spec, validation, bounds)
        run.rounds = [self.round_row(0, best, best_train, best_val)]
        self.show_rounds(run)
        if best_train.provable == 0:
            self.finish(run, LoopStop.TOO_FEW_CASES, best)
            return
        pruned = self.prune(run, best, developed)
        if pruned != best:
            spec = self.spec(run, pruned)
            s_train, s_val = score(spec, train, bounds), score(spec, validation, bounds)
            run.rounds.append({**self.round_row(0, pruned, s_train, s_val), "pruned": True})
            if (s_val.key(), s_train.key()) >= (best_val.key(), best_train.key()):
                best, best_train, best_val = pruned, s_train, s_val
            spec = self.spec(run, best)
        problems: list[str] = []
        current, current_train = best, best_train
        stop = LoopStop.ROUND_CAP
        for n in range(1, caps.max_rounds + 1):
            # What only a person may write is neither shown to the drafter nor changed by it.
            fixed = [p for p in current if is_by_hand(p)]
            room = caps.max_predicates - len(fixed)
            if not room:
                stop = LoopStop.NO_ROOM
                break
            try:
                drafted = ai_engine.plan_draft(
                    self.request(goal, current, current_train, train, spec, problems)
                )
            except AIEngineUnavailable as e:
                logger.warning("plans: loop %s round %s: drafter failed: %s", run.id, n, e)
                stop = LoopStop.DRAFTER_FAILED
                break
            proposed = drafted.proposed_context
            problems = lint(proposed, bounds, room, drafted=True)
            if problems:
                run.rounds.append({"round": n, "context": proposed, "lint": problems})
                self.show_rounds(run)
                continue
            said = {meaning_of(p, bounds) for p in fixed}
            added = [p for p in proposed if meaning_of(p, bounds) not in said]
            proposed = self.prune(run, fixed + added, developed)
            spec = self.spec(run, proposed)
            s_train, s_val = score(spec, train, bounds), score(spec, validation, bounds)
            run.rounds.append(
                {
                    **self.round_row(n, proposed, s_train, s_val),
                    "rationale": drafted.proposed_rationale,
                }
            )
            self.show_rounds(run)
            current, current_train = proposed, s_train
            if (s_val.key(), s_train.key()) <= (best_val.key(), best_train.key()):
                stop = LoopStop.NO_GAIN
                break
            best, best_train, best_val = proposed, s_train, s_val
            if s_val.false_fires == s_val.misses == s_train.false_fires == 0:
                stop = LoopStop.PERFECT
                break
        self.finish(run, stop, best)

    @staticmethod
    def show_rounds(run: PlanLoopRun) -> None:
        """Stores the rounds made so far, while the run is still running."""
        PlanLoopRun.objects.filter(pk=run.pk, state=LoopState.RUNNING.value).update(
            rounds=run.rounds, dataset_counts=run.dataset_counts
        )

    def choose(self, run_id: uuid.UUID, use_suggested: bool, actor: User) -> PlanLoopRun:
        """Records what a person did with a finished run's suggestion; using it writes it, once,
        as the plan's next draft version."""
        with transaction.atomic():
            run = PlanLoopRun.objects.select_for_update().filter(pk=run_id).first()
            if run is None:
                raise PlanError(404, PlanRefusal.NOT_FOUND, "no such loop run")
            if run.state != LoopState.DONE.value:
                raise PlanError(
                    409, PlanRefusal.LOOP_NOT_DONE, "this run has not finished: wait for it"
                )
            if run.choice == LoopChoice.USED.value:
                return run
            if use_suggested:
                run.result_plan = self.use(run, actor)
            run.choice = (LoopChoice.USED if use_suggested else LoopChoice.KEPT).value
            run.chosen_by, run.chosen_at = actor, timezone.now()
            run.save(update_fields=["result_plan", "choice", "chosen_by", "chosen_at"])
        return run

    @staticmethod
    def use(run: PlanLoopRun, actor: User) -> Plan:
        """The run's suggestion as a new draft; refused without one, or once the plan has a
        version newer than the run."""
        if run.result_plan is not None or not run.has_suggestion():
            raise PlanError(
                409, PlanRefusal.NO_SUGGESTION, "this run has no suggestion left to use"
            )
        if Plan.objects.filter(code=run.code, created_at__gt=run.created_at).exists():
            raise PlanError(
                409, PlanRefusal.CHANGED, "the plan changed since this run: test and improve again"
            )
        return plans.new_version(
            run.code, run.best_context, actor, SUGGESTED, run.runbook.code, loop_run=run
        )

    def finish(self, run: PlanLoopRun, stop: LoopStop, best: list[dict[str, Any]]) -> None:
        """Records the stop and the best context, and writes version 1 of a plan that does not
        exist yet; a run failed meanwhile, short of tickets or that no drafter answered writes
        nothing."""
        with transaction.atomic():
            if (
                not PlanLoopRun.objects.select_for_update()
                .filter(pk=run.pk, state=LoopState.RUNNING.value)
                .exists()
            ):
                logger.warning("plans: loop run %s was failed before it finished", run.id)
                return
            run.stop, run.best_context, run.state = stop.value, best, LoopState.DONE.value
            run.finished_at = timezone.now()
            learned = stop is not LoopStop.TOO_FEW_CASES and not (
                stop is LoopStop.DRAFTER_FAILED and best == run.base_context
            )
            if learned and not Plan.objects.filter(code=run.code).exists():
                run.result_plan = plans.create(
                    run.code, Goal(run.goal), run.runbook.code, best, run.requested_by, SUGGESTED
                )
                Plan.objects.filter(pk=run.result_plan.pk).update(loop_run=run)
            run.save()

    def prune(
        self, run: PlanLoopRun, context: list[dict[str, Any]], cases: list[Case]
    ) -> list[dict[str, Any]]:
        """`context` without the predicates that change fewer than `plans.min_predicate_impact`
        of `cases`, the floor approval holds every predicate to: one at a time, the one that
        changes least first, and a person's own last among equals."""
        caps = settings.THRESHOLDS.plans
        kept = list(context)
        while kept:
            changed = impacts(self.spec(run, kept), cases, caps.bounds)
            least = min(range(len(kept)), key=lambda i: (changed[i], is_by_hand(kept[i]), -i))
            if changed[least] >= caps.min_predicate_impact:
                break
            del kept[least]
        return kept

    @staticmethod
    def spec(run: PlanLoopRun, context: list[dict[str, Any]]) -> PlanSpec:
        caps = settings.THRESHOLDS.plans
        return PlanSpec(
            run.code,
            0,
            Goal(run.goal),
            PlanState.DRAFT,
            parse(context, caps.bounds, caps.max_predicates),
            True,
        )

    @staticmethod
    def round_row(
        n: int, context: list[dict[str, Any]], train: Score, val: Score
    ) -> dict[str, Any]:
        return {
            "round": n,
            "context": context,
            "train": train.as_json(),
            "validation": val.as_json(),
        }

    def request(
        self,
        goal: Goal,
        context: list[dict[str, Any]],
        train_score: Score,
        train: list[Case],
        spec: PlanSpec,
        problems: list[str],
    ) -> PlanDraftRequest:
        """What the drafter reads: the beliefs it may name, the part of the current context it may
        change, and the training cases it got right and wrong as beliefs only (never ticket text)."""
        caps = settings.THRESHOLDS.plans
        changeable = [p for p in context if not is_by_hand(p)]
        failures: list[PlanFailure] = []
        for case in train:
            hit = fire(spec, case, caps.bounds)
            wrong = not case.is_fixed_by(hit) if hit is not None else case.is_reachable(spec)
            if not wrong:
                continue
            failures.append(
                PlanFailure(
                    kind="false_fire" if hit is not None else "miss",
                    resources=[self.shown(r) for r in case.resources],
                )
            )
            if len(failures) >= caps.max_failures_shown:
                break
        return PlanDraftRequest(
            goal=goal.value,
            goal_meaning=GOAL_MEANING[goal],
            beliefs=[
                PlanBeliefOption(
                    name=name,
                    kind=spec_.kind.value,
                    values=[v for v in spec_.values if v != "unknown"],
                    ops=sorted(o.value for o in OPS[spec_.kind]),
                    meaning=spec_.meaning,
                )
                for name, spec_ in BELIEFS.items()
                if not spec_.by_hand
            ],
            bounds=sorted(caps.bounds),
            max_predicates=caps.max_predicates - len(context) + len(changeable),
            current_context=changeable,
            train_score=train_score.as_json(),
            failures=failures,
            successes=self.successes(spec, train),
            lint_problems=problems,
        )

    @staticmethod
    def shown(resource: ResourceBeliefs) -> dict[str, Any]:
        """The resource's beliefs the drafter may name."""
        return {k: v for k, v in resource.values.items() if not BELIEFS[k].by_hand}

    @classmethod
    def successes(cls, spec: PlanSpec, train: list[Case]) -> list[PlanSuccess]:
        """The distinct beliefs `spec` fired on correctly in `train`, the most common first."""
        caps = settings.THRESHOLDS.plans
        found: Counter[str] = Counter()
        for case in train:
            hit = fire(spec, case, caps.bounds)
            if hit is None or not case.is_fixed_by(hit):
                continue
            values = next(cls.shown(r) for r in case.resources if r.resource_id == hit)
            found[json.dumps(values, sort_keys=True)] += 1
        return [
            PlanSuccess(cases=n, beliefs=json.loads(values))
            for values, n in found.most_common(caps.max_successes_shown)
        ]


plan_loops = PlanLoops()
