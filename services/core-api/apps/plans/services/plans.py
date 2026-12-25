"""The plan library: creating and versioning plans, the replay that gates approval, the shadow
period and turning a plan live (F23 BR-F23-06..08)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.itsm_mock.models import ExecutorKind, Runbook
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.notifier import Notice, notifier
from apps.plans.domain.beliefs import BELIEFS, UNKNOWN, Lookback
from apps.plans.domain.goals import GOALS, goal_of
from apps.plans.domain.predicates import lint, ops_of
from apps.plans.domain.replay import Case, Score, covered_by, impacts, score, split
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import (
    Goal,
    LiveBlocker,
    PlanError,
    PlanRefusal,
    PlanState,
    Preview,
    Readiness,
    ShadowPick,
    ShadowRecord,
    Split,
    StaffChoice,
    Told,
)
from apps.plans.models import Plan, PlanEvaluation, PlanIntention, PlanLoopRun
from apps.plans.services.history import history
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.tickets.domain.router import ReasonCode
from apps.tickets.models import Ticket

# What the person who turned a plan live must still hold whenever it acts in their name.
_ACTS_AS = (Permission.RUNBOOKS_EXECUTE, Permission.INFRA_OPERATE)


def _reason(reason: str) -> str:
    if not reason.strip():
        raise PlanError(422, PlanRefusal.REASON_REQUIRED, "a reason is required")
    return reason.strip()


class Plans:
    """Reads and changes the plan library."""

    # ── reading ──

    def all(self, picks_shown: int = 0) -> list[Plan]:
        """Every version, with how its shadow period and its live runs are going, and the newest
        `picks_shown` picks of each watching one."""
        found = list(
            Plan.objects.select_related(
                "runbook", "approved_by", "made_live_by", "drafted_by"
            ).prefetch_related("evaluations")
        )
        for plan in found:
            plan.results = PlanIntention.objects.results(plan)
            if plan.state == PlanState.LIVE.value:
                plan.cannot_act = self.refusal(plan) or ""
            if plan.state == PlanState.SHADOW.value:
                plan.record = self.shadow_record(plan)
                plan.blockers = self.blockers(plan, plan.record)
                plan.picks = self.shadow_picks(plan, picks_shown)
        return found

    def intentions(self, limit: int) -> list[PlanIntention]:
        """The newest failures, live runs and shadow picks, up to `limit` of each."""
        found = (
            PlanIntention.objects.select_related("plan", "ticket")
            .with_resource_name()
            .with_followed()
        )
        return found.newest_of_each_kind(limit)

    def loop_runs(self, limit: int) -> list[PlanLoopRun]:
        return list(
            PlanLoopRun.objects.select_related(
                "runbook", "result_plan", "base_plan", "requested_by"
            )[:limit]
        )

    def catalog(self) -> dict[str, Any]:
        """What a context may say: the goals, the beliefs with their ops, the bounds, the cloud
        runbooks."""
        caps = settings.THRESHOLDS.plans
        enrichment = settings.THRESHOLDS.enrichment
        minutes = {
            Lookback.READINGS: settings.THRESHOLDS.cues.lookback_minutes,
            Lookback.CHANGES: enrichment.changes_lookback_minutes,
            Lookback.HISTORY: enrichment.history_days * 24 * 60,
        }
        return {
            "goals": [g.value for g in Goal],
            "beliefs": [
                {
                    "name": name,
                    "kind": spec.kind.value,
                    "values": [v for v in spec.values if v != UNKNOWN],
                    "ops": sorted(o.value for o in ops_of(spec)),
                    "meaning": spec.meaning,
                    "unit": spec.unit.value if spec.unit else "",
                    "lookback_minutes": minutes[spec.lookback] if spec.lookback else 0,
                    "on_demand": spec.on_demand,
                }
                for name, spec in BELIEFS.items()
            ],
            "bounds": caps.bounds,
            "max_predicates": caps.max_predicates,
            "automation_on": rollout.is_live(FlagBranch.RUNBOOK_AUTO),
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
        each evaluation with whether it clears the floors; conditions an earlier version's holdout
        found a false fire for keep that result."""
        caps = settings.THRESHOLDS.plans
        spec, bounds = plan.spec(), caps.bounds
        parts = split(cases, caps.holdout_fraction, caps.validation_fraction)
        developed = parts[Split.TRAIN] + parts[Split.VALIDATION]
        changed = impacts(spec, developed, bounds)
        weak = [i for i, n in enumerate(changed) if n < caps.min_predicate_impact]
        shown = score(spec, developed, bounds).counterexamples
        unproven = bool(weak) and shown < caps.min_predicate_impact
        out = []
        validation = score(spec, parts[Split.VALIDATION], bounds)
        problems = self.floor_problems(validation, [] if unproven else weak, is_holdout=False)
        if unproven:
            problems.append(self.too_few_counterexamples(shown, caps.min_predicate_impact))
        older = score(spec, parts[Split.TRAIN], bounds)
        known = self.known_false_fires(older)
        problems += known + self.coverage_gaps(spec, cases)
        out.append(
            PlanEvaluation.objects.create(
                plan=plan,
                split=Split.VALIDATION.value,
                score={**validation.as_json(), "older_false_fires": older.false_fires},
                impacts=changed,
                passed=not problems,
                problems=problems,
                needs_tickets=bool(problems)
                and (unproven or not weak)
                and not known
                and self.lacks_tickets(validation),
                created_by=actor,
            )
        )
        held = plan.evaluations.filter(split=Split.HOLDOUT.value).first()
        if held is not None and held.needs_tickets:
            held.delete()
            held = None
        refuted = self.refuted(plan) if held is None else None
        if refuted is not None:
            held = PlanEvaluation.objects.create(
                plan=plan,
                split=Split.HOLDOUT.value,
                score=refuted.score,
                passed=refuted.passed,
                problems=refuted.problems,
                created_by=actor,
            )
        if held is None:
            holdout = score(spec, parts[Split.HOLDOUT], bounds)
            problems = self.floor_problems(holdout, [], is_holdout=True)
            held = PlanEvaluation.objects.create(
                plan=plan,
                split=Split.HOLDOUT.value,
                score=holdout.as_json(),
                passed=not problems,
                problems=problems,
                needs_tickets=bool(problems) and self.lacks_tickets(holdout),
                created_by=actor,
            )
        out.append(held)
        return out

    @staticmethod
    def too_few_counterexamples(shown: int, needed: int) -> str:
        return f"only {shown} past tickets show when not to start; at least {needed} are needed"

    @staticmethod
    def lacks_tickets(result: Score) -> bool:
        """Whether a failed replay made no mistake and only had too few tickets to prove it."""
        return not result.false_fires and (result.fires > 0 or result.provable == 0)

    @staticmethod
    def automatable() -> list[tuple[Goal, Runbook]]:
        """Each cloud runbook that sends a goal's change, with that goal."""
        runbooks = Runbook.objects.filter(executor=ExecutorKind.INFRA.value).order_by("code")
        return [(g, r) for r in runbooks if (g := goal_of(r.config.get("change", ""))) is not None]

    def readiness(self) -> list[Readiness]:
        """For each runbook a plan can run, how far the past tickets are from being able to draft
        and to pass a plan."""
        return [self.readiness_of(goal, runbook) for goal, runbook in self.automatable()]

    @staticmethod
    def readiness_of(goal: Goal, runbook: Runbook) -> Readiness:
        caps = settings.THRESHOLDS.plans
        cases = history.cases(runbook)
        parts = split(cases, caps.holdout_fraction, caps.validation_fraction)
        bare = PlanSpec("bare", 0, goal, PlanState.DRAFT, (), True)
        final = score(bare, parts[Split.HOLDOUT], caps.bounds)
        older = score(bare, parts[Split.TRAIN], caps.bounds)
        return Readiness(
            goal=goal,
            runbook=runbook.code,
            tickets=len(cases),
            right=final.provable,
            right_needed=caps.min_true_fires,
            wrong=final.counterexamples,
            wrong_needed=caps.min_counterexamples,
            can_suggest=older.provable > 0,
            runs=score(bare, [c for c in cases if not c.simulated], caps.bounds).provable,
            runs_needed=caps.min_runs_to_draft,
            has_plan=Plan.objects.filter(runbook=runbook).exists(),
        )

    def preview(self, goal: Goal, runbook_code: str, context: list[dict[str, Any]]) -> Preview:
        """What the context would have done on past tickets, without the holdout and without
        storing anything."""
        caps = settings.THRESHOLDS.plans
        problems = lint(context, caps.bounds, caps.max_predicates)
        runbook = Runbook.objects.filter(code=runbook_code).first()
        if runbook is None:
            raise PlanError(404, PlanRefusal.RUNBOOK_INVALID, "no such runbook")
        if problems:
            return Preview(problems)
        spec = Plan(code="preview", version=1, goal=goal.value, runbook=runbook, context=context)
        parts = split(history.cases(runbook), caps.holdout_fraction, caps.validation_fraction)
        cases = parts[Split.TRAIN] + parts[Split.VALIDATION]
        result = score(spec.spec(), cases, caps.bounds)
        changed = impacts(spec.spec(), cases, caps.bounds)
        return Preview(
            problems=[],
            tickets=len(cases),
            right=result.true_fires,
            wrong=result.false_fires,
            missed=result.misses,
            wrong_tickets=tuple(result.false_fire_tickets[:5]),
            idle=tuple(i for i, n in enumerate(changed) if n < caps.min_predicate_impact)
            if result.counterexamples >= caps.min_predicate_impact
            else (),
        )

    @staticmethod
    def refuted(plan: Plan) -> PlanEvaluation | None:
        """The holdout replay of an earlier version with the same conditions that had a false
        fire, or None."""
        earlier = PlanEvaluation.objects.select_related("plan").filter(
            plan__code=plan.code, split=Split.HOLDOUT.value, score__false_fires__gt=0
        )
        return next((e for e in earlier if e.plan.conditions() == plan.conditions()), None)

    @staticmethod
    def known_false_fires(train: Score) -> list[str]:
        """Why the training tickets refuse the version: ones it would have acted on wrongly."""
        if not train.false_fires:
            return []
        shown = ", ".join(train.false_fire_tickets[:5])
        return [f"it would have been wrong on {train.false_fires} older tickets: {shown}"]

    @staticmethod
    def coverage_gaps(spec: PlanSpec, cases: list[Case]) -> list[str]:
        """The facts too few of the version's right starts agree on, each of which would keep it
        from ever acting."""
        caps = settings.THRESHOLDS.plans
        right = score(spec, cases, caps.bounds).true_fires
        if right < caps.min_covered_starts:
            too_few = (
                f"it was right on {right} past tickets; it needs {caps.min_covered_starts} to act"
            )
            return [too_few] if right else []
        covered = covered_by(spec, cases, caps.bounds, caps.min_covered_starts)
        return [
            f"fewer than {caps.min_covered_starts} of its right starts agree on "
            f"{BELIEFS[belief].meaning}, so it would never act"
            for belief, kinds in covered.items()
            if not kinds
        ]

    @staticmethod
    def floor_problems(result: Score, weak: list[int], *, is_holdout: bool) -> list[str]:
        caps = settings.THRESHOLDS.plans
        problems = []
        if result.precision is None:
            problems.append(
                "it matched no past ticket"
                if result.provable
                else "no past ticket has a server a plan could start"
            )
        elif result.precision < caps.min_precision:
            problems.append(
                f"{result.false_fires} of its {result.fires} starts were wrong; at least "
                f"{caps.min_precision:.0%} must be right"
            )
        if is_holdout and result.true_fires < caps.min_true_fires:
            problems.append(
                f"it was right on {result.true_fires} tickets; at least {caps.min_true_fires} are needed"
            )
        if is_holdout and result.counterexamples < caps.min_counterexamples:
            problems.append(
                Plans.too_few_counterexamples(result.counterexamples, caps.min_counterexamples)
            )
        problems += [
            f"condition {i + 1} changes the answer on fewer than {caps.min_predicate_impact} tickets: "
            "remove it"
            for i in weak
        ]
        return problems

    def approve(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Moves a draft that clears every floor into shadow, with what its correct starts
        covered; refuses one that doesn't, keeping
        the evaluations."""
        why = _reason(reason)
        plan = self.version(code, version)
        if plan.state != PlanState.DRAFT.value:
            raise PlanError(
                409, PlanRefusal.NOT_DRAFT, "only a draft can be approved: refresh the page"
            )
        cases = history.cases(plan.runbook)
        evaluations = self.evaluate(plan, actor, cases)
        failed = {e.split: e.problems for e in evaluations if not e.passed}
        if failed:
            self.audit("plan_replay_failed", plan, actor, why, {"problems": failed})
            raise PlanError(
                409, PlanRefusal.REPLAY_FAILED, "the test on past tickets did not pass", failed
            )
        caps = settings.THRESHOLDS.plans
        covered = covered_by(plan.spec(), cases, caps.bounds, caps.min_covered_starts)
        now = timezone.now()
        with transaction.atomic():
            updated = Plan.objects.filter(pk=plan.pk, state=PlanState.DRAFT.value).update(
                state=PlanState.SHADOW.value,
                covered=covered,
                approved_by=actor,
                approved_at=now,
                shadow_started_at=now,
                told="",
            )
            if not updated:
                raise PlanError(
                    409, PlanRefusal.NOT_DRAFT, "only a draft can be approved: refresh the page"
                )
        plan.refresh_from_db()
        self.audit("plan_approved", plan, actor, why)
        return plan

    def make_live(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Turns a shadow version live once its shadow period is over and what it would have done
        matched what staff did, retiring the live one;
        only a person who may change the cloud and run runbooks turns one live."""
        why = _reason(reason)
        if not Access.of(actor).holds(Permission.INFRA_OPERATE):
            raise PlanError(
                403,
                PlanRefusal.CANNOT_OPERATE,
                "turning a plan live also needs permission to change cloud servers",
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
                raise PlanError(
                    409,
                    PlanRefusal.NOT_SHADOW,
                    "only a version that is watching can be turned live: refresh the page",
                )
            ends = plan.shadow_ends_at()
            if ends is None or timezone.now() < ends:
                raise PlanError(
                    409,
                    PlanRefusal.SHADOW_TOO_SHORT,
                    "the watching period is not over",
                    {"shadow_ends_at": ends.isoformat() if ends else None},
                )
            if not plan.runbook.is_runnable():
                raise PlanError(
                    409,
                    PlanRefusal.RUNBOOK_INVALID,
                    "the plan's runbook is off: turn it on in the runbook catalog first",
                )
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"plan-goal:{plan.goal}"]
                )
            rival = (
                Plan.objects.filter(goal=plan.goal, state=PlanState.LIVE.value)
                .exclude(code=code)
                .first()
            )
            if rival is not None:
                raise PlanError(
                    409,
                    PlanRefusal.RIVAL_LIVE,
                    f"stop {rival.title()} first: with two live plans for the same problem, "
                    "neither acts",
                )
            problems = self.shadow_problems(plan)
            if problems:
                raise PlanError(
                    409, PlanRefusal.SHADOW_UNPROVEN, "; ".join(problems), {"problems": problems}
                )
            now = timezone.now()
            Plan.objects.filter(code=code, state=PlanState.LIVE.value).update(
                state=PlanState.RETIRED.value, retired_at=now
            )
            plan.state, plan.made_live_by, plan.made_live_at = PlanState.LIVE.value, actor, now
            plan.paused_at = None
            plan.save(update_fields=["state", "made_live_by", "made_live_at", "paused_at"])
        self.audit("plan_live", plan, actor, why)
        return plan

    @staticmethod
    def refusal(plan: Plan) -> str | None:
        """Why the plan may not act now, or None: its runbook now makes another change, or the
        person who turned it live is no longer active or no longer holds what acting needs."""
        if plan.runbook.config.get("change") != GOALS[plan.goal_enum()].change:
            return "the runbook no longer makes the change this plan was tested with"
        person = plan.made_live_by
        if person is None or not person.is_active:
            return "the person who turned the plan live is no longer active"
        access = Access.of(person)
        if not all(access.holds(p) for p in _ACTS_AS):
            return "the person who turned the plan live may no longer change cloud servers"
        return None

    def take_over(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Has a live version act in `actor`'s name once the person who turned it live no longer
        can."""
        why = _reason(reason)
        if not Access.of(actor).holds(Permission.INFRA_OPERATE):
            raise PlanError(
                403,
                PlanRefusal.CANNOT_OPERATE,
                "taking a plan over also needs permission to change cloud servers",
            )
        plan = self.version(code, version)
        if plan.state != PlanState.LIVE.value or self.refusal(plan) is None:
            raise PlanError(
                409,
                PlanRefusal.NOT_TAKEABLE,
                "only a live plan whose person can no longer change cloud servers can be taken over",
            )
        before = plan.made_live_by
        taken = Plan.objects.filter(
            pk=plan.pk, state=PlanState.LIVE.value, made_live_by=before
        ).update(made_live_by=actor, made_live_at=timezone.now())
        if not taken:
            raise PlanError(409, PlanRefusal.NOT_TAKEABLE, "it just changed: refresh the page")
        plan.refresh_from_db()
        self.audit(
            "plan_taken_over", plan, actor, why, {"from": before.username if before else None}
        )
        return plan

    @staticmethod
    def staff_choices(
        picks: Iterable[PlanIntention], runbook: Runbook
    ) -> dict[uuid.UUID, StaffChoice]:
        """What staff did about the server of each of `picks`, by its id."""
        done = [i for i in picks if i.ticket.resolved_at is not None]
        fixes = history.started([i.cue_run for i in done], runbook)

        def choice(pick: PlanIntention) -> StaffChoice:
            if pick.ticket.resolved_at is None:
                return StaffChoice.WAITING
            started = fixes[pick.ticket_id]
            if started is None:
                return StaffChoice.ANOTHER_WAY
            if pick.ticket.reopened_count:
                return StaffChoice.REOPENED
            return StaffChoice.SAME if pick.resource_id in started else StaffChoice.NOT_STARTED

        return {i.pk: choice(i) for i in picks}

    def shadow_record(self, plan: Plan) -> ShadowRecord:
        """How the version's shadow picks on tickets since resolved compare with what staff did; a
        ticket whose server was started without the runbook is left out."""
        found = list(
            PlanIntention.objects.shadow_on_real_tickets(plan)
            .filter(ticket__resolved_at__isnull=False)
            .with_ticket_and_servers()
        )
        choices = self.staff_choices(found, plan.runbook)
        picked = {
            (i.ticket.public_id, i.resource_id): choices[i.pk]
            for i in found
            if choices[i.pk] is not StaffChoice.ANOTHER_WAY
        }
        wrong = sorted(
            ticket for (ticket, _), choice in picked.items() if choice is not StaffChoice.SAME
        )
        return ShadowRecord(
            right=len(picked) - len(wrong),
            wrong_tickets=wrong,
            needed=settings.THRESHOLDS.plans.min_shadow_results,
        )

    def shadow_picks(self, plan: Plan, limit: int) -> list[ShadowPick]:
        """The version's newest `limit` shadow picks, each with what staff did."""
        found = list(
            PlanIntention.objects.shadow_on_real_tickets(plan)
            .with_ticket_and_servers()
            .with_resource_name()[:limit]
        )
        choices = self.staff_choices(found, plan.runbook)
        return [
            ShadowPick(
                ticket=i.ticket.public_id,
                resource_id=i.resource_id,
                resource_name=i.resource_name,
                created_at=i.created_at,
                staff=choices[i.pk],
            )
            for i in found
        ]

    @staticmethod
    def blockers(plan: Plan, record: ShadowRecord) -> list[LiveBlocker]:
        """What still keeps a shadow version from being turned live."""
        ends = plan.shadow_ends_at()
        found = []
        if ends is None or timezone.now() < ends:
            found.append(LiveBlocker.SHADOW_DAYS)
        if record.right < record.needed:
            found.append(LiveBlocker.FEW_MATCHES)
        if record.wrong_tickets:
            found.append(LiveBlocker.WRONG_PICKS)
        if not plan.runbook.is_runnable():
            found.append(LiveBlocker.RUNBOOK_OFF)
        return found

    def shadow_problems(self, plan: Plan) -> list[str]:
        """Why the version's shadow record does not support turning it live: a pick staff did not
        make on a ticket since resolved, or too few picks they did."""
        record = self.shadow_record(plan)
        right, wrong, needed = record.right, record.wrong_tickets, record.needed
        problems = []
        if wrong:
            problems.append(f"while watching it would have been wrong on {', '.join(wrong)}")
        if right < needed:
            problems.append(
                f"while watching it matched staff on {right} of the {needed} resolved tickets needed"
            )
        return problems

    def retire(self, code: str, version: int, actor: User, reason: str) -> Plan:
        """Stops a version from ever being selected."""
        why = _reason(reason)
        plan = self.version(code, version)
        if plan.state == PlanState.RETIRED.value:
            raise PlanError(409, PlanRefusal.NOT_RETIRABLE, "this version is already stopped")
        plan.state, plan.retired_at = PlanState.RETIRED.value, timezone.now()
        plan.save(update_fields=["state", "retired_at"])
        self.audit("plan_retired", plan, actor, why)
        return plan

    def pause_failing(self) -> int:
        """Pauses every live version whose newest starts all failed or were reopened; how many."""
        live = Plan.objects.filter(state=PlanState.LIVE.value).select_related("made_live_by")
        return sum(self.pause_if_failing(plan) for plan in live)

    def pause_if_failing(self, plan: Plan, ticket: Ticket | None = None) -> bool:
        """Sends a live version whose newest starts all failed or were reopened back to a new
        shadow period and tells the people behind it; whether it did. One whose person can no
        longer act stays live, to be taken over."""
        in_a_row = settings.THRESHOLDS.plans.max_failures_in_a_row
        if self.refusal(plan) or not PlanIntention.objects.keeps_failing(plan, in_a_row):
            return False
        now = timezone.now()
        paused = Plan.objects.filter(pk=plan.pk, state=PlanState.LIVE.value).update(
            state=PlanState.SHADOW.value, shadow_started_at=now, paused_at=now, told=""
        )
        if not paused:
            return False
        plan.refresh_from_db()
        reason = ReasonCode.RUNBOOK_PLAN_PAUSED.value
        self.audit("plan_paused", plan, None, reason, {"failures_in_a_row": in_a_row})
        self.tell(
            plan,
            NotificationEvent.PLAN_PAUSED,
            f"{plan.title()} stopped itself: its last {in_a_row} starts failed or were reopened. "
            "It only watches now; start servers yourself.",
            ticket,
            reason,
        )
        return True

    def tell_progress(self) -> int:
        """Tells the people behind each watching version, once, that it is ready to turn live or
        would have made a mistake; how many versions it told them about."""
        told = 0
        for plan in Plan.objects.filter(state=PlanState.SHADOW.value).select_related("runbook"):
            blockers = self.blockers(plan, self.shadow_record(plan))
            if LiveBlocker.WRONG_PICKS in blockers:
                news, text = Told.WRONG, "would have made a mistake while watching. Look at it."
            elif not blockers:
                news, text = Told.READY, "finished watching and is ready to turn live."
            else:
                continue
            if not Plan.objects.filter(pk=plan.pk).exclude(told=news.value).update(told=news.value):
                continue
            self.tell(plan, NotificationEvent.PLAN_PROGRESS, f"{plan.title()} {text}")
            told += 1
        return told

    @staticmethod
    def tell(
        plan: Plan,
        event: NotificationEvent,
        message: str,
        ticket: Ticket | None = None,
        reason: str = "",
    ) -> None:
        """`event`'s notice to the people who drafted, approved and turned the version live."""
        people = (plan.made_live_by, plan.approved_by, plan.drafted_by)
        notifier.emit(
            event,
            ticket,
            Notice(
                message=message,
                reason=reason,
                link=f"/admin/settings/runbooks/{plan.runbook.code}",
                data={"plan": plan.code, "version": str(plan.version)},
                subjects=tuple({p.id: p for p in people if p is not None}.values()),
            ),
        )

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
