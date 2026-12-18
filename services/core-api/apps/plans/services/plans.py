"""The plan library: creating and versioning plans, the replay that gates approval, the shadow
period and turning a plan live (F23 BR-F23-06..08)."""

from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.itsm_mock.models import ExecutorKind, Runbook
from apps.plans.domain.goals import GOALS
from apps.plans.domain.beliefs import BELIEFS, UNKNOWN
from apps.plans.domain.predicates import OPS, lint
from apps.plans.domain.replay import Case, Score, impacts, score, split
from apps.plans.domain.vocabulary import Goal, PlanError, PlanRefusal, PlanState, Split
from apps.plans.models import Plan, PlanEvaluation, PlanIntention, PlanLoopRun
from apps.plans.services.history import history


def _reason(reason: str) -> str:
    if not reason.strip():
        raise PlanError(422, PlanRefusal.REASON_REQUIRED, "a reason is required")
    return reason.strip()


class Plans:
    """Reads and changes the plan library."""

    # ── reading ──

    def all(self) -> list[Plan]:
        return list(
            Plan.objects.select_related(
                "runbook", "approved_by", "made_live_by", "drafted_by"
            ).prefetch_related("evaluations")
        )

    def intentions(self, limit: int) -> list[PlanIntention]:
        return list(PlanIntention.objects.select_related("plan", "ticket")[:limit])

    def loop_runs(self, limit: int) -> list[PlanLoopRun]:
        return list(PlanLoopRun.objects.select_related("result_plan", "requested_by")[:limit])

    def catalog(self) -> dict[str, Any]:
        """What a context may say: the goals, the beliefs with their ops, the bounds, the cloud
        runbooks."""
        caps = settings.THRESHOLDS.plans
        return {
            "goals": [g.value for g in Goal],
            "beliefs": [
                {
                    "name": name,
                    "kind": spec.kind.value,
                    "values": [v for v in spec.values if v != UNKNOWN],
                    "ops": sorted(o.value for o in OPS[spec.kind]),
                    "meaning": spec.meaning,
                }
                for name, spec in BELIEFS.items()
            ],
            "bounds": caps.bounds,
            "max_predicates": caps.max_predicates,
            "runbooks": list(
                Runbook.objects.filter(executor=ExecutorKind.INFRA.value).values_list(
                    "code", flat=True
                )
            ),
        }

    def version(self, code: str, version: int) -> Plan:
        plan = Plan.objects.select_related("runbook").filter(code=code, version=version).first()
        if plan is None:
            raise PlanError(404, PlanRefusal.NOT_FOUND, "no such plan version")
        return plan

    # ── writing a version ──

    def check(self, goal: Goal, runbook_code: str, context: Any) -> Runbook:
        """The runbook a plan for `goal` may run, once `context` passes the lint."""
        caps = settings.THRESHOLDS.plans
        problems = lint(context, caps.bounds, caps.max_predicates)
        if problems:
            raise PlanError(422, PlanRefusal.CONTEXT_INVALID, "the context is invalid", problems)
        runbook = Runbook.objects.filter(code=runbook_code).first()
        if (
            runbook is None
            or runbook.executor != ExecutorKind.INFRA.value
            or runbook.config.get("change") != GOALS[goal].change
        ):
            raise PlanError(
                422,
                PlanRefusal.RUNBOOK_INVALID,
                f"a {goal.value} plan runs a cloud runbook that sends {GOALS[goal].change}",
            )
        return runbook

    def create(
        self, code: str, goal: Goal, runbook_code: str, context: Any, actor: User, reason: str
    ) -> Plan:
        """Version 1 of a new plan, in draft."""
        why = _reason(reason)
        runbook = self.check(goal, runbook_code, context)
        if Plan.objects.filter(code=code).exists():
            raise PlanError(409, PlanRefusal.EXISTS, "a plan with this code exists")
        plan = Plan.objects.create(
            code=code,
            version=1,
            goal=goal.value,
            runbook=runbook,
            context=context,
            reason=why,
            drafted_by=actor,
        )
        self.audit("plan_drafted", plan, actor, why)
        return plan

    def new_version(
        self,
        code: str,
        context: Any,
        actor: User | None,
        reason: str,
        runbook_code: str | None = None,
        loop_run: PlanLoopRun | None = None,
    ) -> Plan:
        """The next version of a plan, in draft; every earlier version keeps its state."""
        why = _reason(reason)
        with transaction.atomic():
            latest = Plan.objects.select_for_update().filter(code=code).order_by("-version").first()
            if latest is None:
                raise PlanError(404, PlanRefusal.NOT_FOUND, "no such plan")
            goal = latest.goal_enum()
            runbook = self.check(goal, runbook_code or latest.runbook.code, context)
            top = Plan.objects.filter(code=code).aggregate(top=Max("version"))["top"]
            plan = Plan.objects.create(
                code=code,
                version=top + 1,
                goal=goal.value,
                runbook=runbook,
                context=context,
                reason=why,
                drafted_by=actor,
                loop_run=loop_run,
            )
        self.audit("plan_drafted", plan, actor, why)
        return plan

    # ── approval: core-api's own replay ──

    def evaluate(self, plan: Plan, actor: User | None, cases: list[Case]) -> list[PlanEvaluation]:
        """Replays the version on validation and, once per version, on the holdout, and stores
        each evaluation with whether it clears the floors."""
        caps = settings.THRESHOLDS.plans
        spec, bounds = plan.spec(), caps.bounds
        parts = split(cases, caps.holdout_fraction, caps.validation_fraction)
        developed = parts[Split.TRAIN] + parts[Split.VALIDATION]
        changed = impacts(spec, developed, bounds)
        weak = [i for i, n in enumerate(changed) if n < caps.min_predicate_impact]
        out = []
        validation = score(spec, parts[Split.VALIDATION], bounds)
        problems = self.floor_problems(validation, weak, needs_true_fires=False)
        out.append(
            PlanEvaluation.objects.create(
                plan=plan,
                split=Split.VALIDATION.value,
                score=validation.as_json(),
                impacts=changed,
                passed=not problems,
                problems=problems,
                created_by=actor,
            )
        )
        held = plan.evaluations.filter(split=Split.HOLDOUT.value).first()
        if held is None:
            holdout = score(spec, parts[Split.HOLDOUT], bounds)
            problems = self.floor_problems(holdout, [], needs_true_fires=True)
            held = PlanEvaluation.objects.create(
                plan=plan,
                split=Split.HOLDOUT.value,
                score=holdout.as_json(),
                passed=not problems,
                problems=problems,
                created_by=actor,
            )
        out.append(held)
        return out

    @staticmethod
    def floor_problems(result: Score, weak: list[int], *, needs_true_fires: bool) -> list[str]:
        caps = settings.THRESHOLDS.plans
        problems = []
        if result.precision is None:
            problems.append("it fired on no case")
        elif result.precision < caps.min_precision:
            problems.append(f"precision {result.precision:.3f} is below {caps.min_precision}")
        if needs_true_fires and result.true_fires < caps.min_true_fires:
            problems.append(f"{result.true_fires} true fires, fewer than {caps.min_true_fires}")
        problems += [
            f"predicate {i} changes fewer than {caps.min_predicate_impact} cases" for i in weak
        ]
        return problems

    def approve(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Moves a draft that clears every floor into shadow; refuses one that doesn't, keeping
        the evaluations."""
        why = _reason(reason)
        plan = self.version(code, version)
        if plan.state != PlanState.DRAFT.value:
            raise PlanError(409, PlanRefusal.NOT_DRAFT, "only a draft is approved")
        evaluations = self.evaluate(plan, actor, history.cases())
        failed = {e.split: e.problems for e in evaluations if not e.passed}
        if failed:
            self.audit("plan_replay_failed", plan, actor, why, {"problems": failed})
            raise PlanError(409, PlanRefusal.REPLAY_FAILED, "the replay is below a floor", failed)
        now = timezone.now()
        with transaction.atomic():
            updated = Plan.objects.filter(pk=plan.pk, state=PlanState.DRAFT.value).update(
                state=PlanState.SHADOW.value,
                approved_by=actor,
                approved_at=now,
                shadow_started_at=now,
            )
            if not updated:
                raise PlanError(409, PlanRefusal.NOT_DRAFT, "only a draft is approved")
        plan.refresh_from_db()
        self.audit("plan_approved", plan, actor, why)
        return plan

    def make_live(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Turns a shadow version live once its shadow period is over, retiring the live one;
        only a person who may change the cloud and run runbooks turns one live."""
        why = _reason(reason)
        if not Access.of(actor).holds(Permission.INFRA_OPERATE):
            raise PlanError(
                403, PlanRefusal.CANNOT_OPERATE, "turning a plan live needs infra:operate too"
            )
        with transaction.atomic():
            plan = (
                Plan.objects.select_for_update()
                .select_related("runbook")
                .filter(code=code, version=version)
                .first()
            )
            if plan is None:
                raise PlanError(404, PlanRefusal.NOT_FOUND, "no such plan version")
            if plan.state != PlanState.SHADOW.value:
                raise PlanError(409, PlanRefusal.NOT_SHADOW, "only a plan in shadow turns live")
            ends = plan.shadow_ends_at()
            if ends is None or timezone.now() < ends:
                raise PlanError(
                    409,
                    PlanRefusal.SHADOW_TOO_SHORT,
                    "the shadow period is not over",
                    {"shadow_ends_at": ends.isoformat() if ends else None},
                )
            if not plan.runbook.is_runnable():
                raise PlanError(
                    409, PlanRefusal.RUNBOOK_INVALID, "the plan's runbook is not approved and on"
                )
            now = timezone.now()
            Plan.objects.filter(code=code, state=PlanState.LIVE.value).update(
                state=PlanState.RETIRED.value, retired_at=now
            )
            plan.state, plan.made_live_by, plan.made_live_at = PlanState.LIVE.value, actor, now
            plan.save(update_fields=["state", "made_live_by", "made_live_at"])
        self.audit("plan_live", plan, actor, why)
        return plan

    def retire(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Stops a version from ever being selected."""
        why = _reason(reason)
        plan = self.version(code, version)
        if plan.state == PlanState.RETIRED.value:
            raise PlanError(409, PlanRefusal.NOT_RETIRABLE, "the version is already retired")
        plan.state, plan.retired_at = PlanState.RETIRED.value, timezone.now()
        plan.save(update_fields=["state", "retired_at"])
        self.audit("plan_retired", plan, actor, why)
        return plan

    @staticmethod
    def audit(
        event: str,
        plan: Plan,
        actor: User | None,
        reason: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        AuditLog.objects.record(
            event,
            actor_type="human" if actor else "system",
            actor_id=actor.id if actor else None,
            payload={
                "plan": plan.code,
                "version": plan.version,
                "state": plan.state,
                "reason": reason,
                **(extra or {}),
            },
        )

    def loop_run(self, run_id: uuid.UUID) -> PlanLoopRun:
        run = PlanLoopRun.objects.filter(pk=run_id).first()
        if run is None:
            raise PlanError(404, PlanRefusal.NOT_FOUND, "no such loop run")
        return run


plans = Plans()
