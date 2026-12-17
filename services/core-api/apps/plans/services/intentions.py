"""What a ticket's handoff cues start: the guards, plan selection, shadow and live intentions, the
change a live one sends once, and the goal check after it (F23 BR-F23-04..11)."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.permissions import Caller
from apps.audit.models import AuditLog
from apps.infra.clients.backends import BackendUnavailable
from apps.infra.domain.vocabulary import CueChange, CueRunOutcome, InfraError, InfraOutcomeUnknown
from apps.infra.models import CueRun
from apps.infra.services.changes import InfraChanges
from apps.lifecycle.domain.vocabulary import TRIAGE_STATUSES
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.notifier import Notice, notifier
from apps.plans.domain.goals import GOALS
from apps.plans.domain.selection import Guards, Pick, select
from apps.plans.domain.vocabulary import IntentionMode, IntentionState, Skip
from apps.plans.models import Plan, PlanIntention
from apps.plans.services.history import beliefs_of
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.tickets.domain.router import ReasonCode
from apps.tickets.models import CommentVisibility, Ticket
from apps.tickets.services.comments import comments

logger = logging.getLogger(__name__)

_FAILED = {
    IntentionState.SEND_FAILED: ReasonCode.RUNBOOK_SEND_FAILED,
    IntentionState.OUTCOME_UNKNOWN: ReasonCode.RUNBOOK_OUTCOME_UNKNOWN,
    IntentionState.GOAL_NOT_REACHED: ReasonCode.RUNBOOK_GOAL_NOT_REACHED,
}


class Intentions:
    """Starts, records and checks the intentions a ticket's handoff cues call for."""

    # ── after the handoff cues ──

    def on_handoff_cues(self, run: CueRun) -> None:
        """Queues the plan check of a finished handoff run on commit while `runbook_auto` is
        live; never undoes the run it follows."""
        try:
            if not rollout.is_live(FlagBranch.RUNBOOK_AUTO):
                return
        except Exception:  # noqa: BLE001 — plans never undo the cue run they follow
            logger.exception("plans: reading the runbook_auto flag failed for run %s", run.id)
            return
        from apps.plans import tasks

        run_id = str(run.id)
        transaction.on_commit(lambda: tasks.consider.delay(run_id), robust=True)

    def guards(self, run: CueRun, resource_ids: list[str]) -> Guards:
        """The facts the fixed safety guards read for `run`'s ticket, read now."""
        ticket = run.ticket
        since = timezone.now() - timedelta(minutes=settings.THRESHOLDS.plans.recent_run_minutes)
        return Guards(
            flag_live=rollout.is_live(FlagBranch.RUNBOOK_AUTO),
            ticket_open=ticket.resolved_at is None and ticket.status not in TRIAGE_STATUSES,
            held_by_security=ticket.is_held_by_security() or ticket.has_unsafe_text(),
            in_incident=ticket.incident_id is not None,
            cues_done=run.outcome == CueRunOutcome.DONE.value and run.transfer_id is not None,
            recently_run=PlanIntention.objects.recent_on(resource_ids, since),
        )

    def consider(self, run_id: uuid.UUID) -> None:
        """Selects at most one live plan for the handoff run's ticket and acts on it, and records
        every shadow plan that applies."""
        run = CueRun.objects.select_related("ticket__reporter").filter(pk=run_id).first()
        if run is None:
            return
        candidates = beliefs_of(run)
        rows = {(p.code, p.version): p for p in Plan.objects.selectable()}
        selection = select(
            [p.spec() for p in rows.values()],
            candidates,
            self.guards(run, [c.resource_id for c in candidates]),
            settings.THRESHOLDS.plans.bounds,
        )
        for pick in selection.shadow:
            self.record(run, rows[(pick.plan.code, pick.plan.version)], pick, IntentionMode.SHADOW)
        if selection.skip is Skip.PLAN_AMBIGUOUS:
            self.skipped(run, selection.skip)
        if selection.live is None:
            logger.info("plans: %s: %s", run.ticket.public_id, selection.skip)
            return
        plan = rows[(selection.live.plan.code, selection.live.plan.version)]
        intention = self.record(run, plan, selection.live, IntentionMode.LIVE)
        if intention is not None:
            self.act(intention)

    def skipped(self, run: CueRun, skip: Skip) -> None:
        """Audits a selection that found two live picks, so none acted."""
        AuditLog.objects.record(
            "plan_skipped",
            actor_type="system",
            ticket_id=run.ticket_id,
            payload={"cue_run": str(run.id), "skip": skip.value},
        )

    def record(
        self, run: CueRun, plan: Plan, pick: Pick, mode: IntentionMode
    ) -> PlanIntention | None:
        """Writes the intention before anything acts; None when this run already has it."""
        try:
            with transaction.atomic():
                return PlanIntention.objects.create(
                    ticket=run.ticket,
                    plan=plan,
                    cue_run=run,
                    resource_id=pick.resource.resource_id,
                    project_id=pick.resource.project_id,
                    mode=mode.value,
                    state=(
                        IntentionState.SHADOW
                        if mode is IntentionMode.SHADOW
                        else IntentionState.PENDING
                    ).value,
                    beliefs=pick.resource.values,
                )
        except IntegrityError:
            return None

    # ── a live intention acts ──

    def act(self, intention: PlanIntention) -> None:
        """Sends the plan's change once, in the name of the person who turned it live; a refusal
        or a lost answer is handed to the ticket's people, a sent change is checked later."""
        plan, ticket = intention.plan, intention.ticket
        assert plan.made_live_by is not None
        caller = Caller(user=plan.made_live_by, route="plans.act", method="TASK")
        assert GOALS[plan.goal_enum()].change == "start"
        name = f"{plan.code} v{plan.version}"
        try:
            changes = InfraChanges.for_plan(caller, ticket, name)
            changes.start(intention.resource_id, ticket.public_id)
        except InfraOutcomeUnknown as e:
            self.fail(intention, IntentionState.OUTCOME_UNKNOWN, e.message)
            return
        except (InfraError, BackendUnavailable) as e:
            self.fail(intention, IntentionState.SEND_FAILED, str(e))
            return
        except Exception as e:  # noqa: BLE001 — a failed send reaches a person, never "fine"
            logger.exception("plans: %s on %s failed", name, ticket.public_id)
            self.fail(intention, IntentionState.SEND_FAILED, type(e).__name__)
            return
        intention.state, intention.sent_at = IntentionState.SENT.value, timezone.now()
        intention.save(update_fields=["state", "sent_at"])
        from apps.plans import tasks

        intention_id = str(intention.id)
        delay = settings.THRESHOLDS.plans.recheck_delay_seconds
        transaction.on_commit(
            lambda: tasks.check_goal.apply_async((intention_id,), countdown=delay), robust=True
        )

    # ── the goal check ──

    def check_goal(self, intention_id: uuid.UUID) -> None:
        """Queues the re-read of a sent intention's handoff cues, once."""
        with transaction.atomic():
            intention = (
                PlanIntention.objects.select_for_update()
                .select_related("ticket", "cue_run")
                .filter(pk=intention_id, state=IntentionState.SENT.value, recheck_run__isnull=True)
                .first()
            )
            if intention is None:
                return
            from apps.infra.services.cues import cues

            intention.recheck_run = cues.plan_recheck(intention.ticket, intention.cue_run)
            intention.save(update_fields=["recheck_run"])

    def on_recheck_done(self, run: CueRun) -> None:
        """Judges the sent intention whose goal check `run` was."""
        intention = (
            PlanIntention.objects.select_related("plan", "ticket")
            .filter(recheck_run=run, state=IntentionState.SENT.value)
            .first()
        )
        if intention is not None:
            self.judge(intention, run)

    def judge(self, intention: PlanIntention, run: CueRun) -> None:
        """Succeeds only when the goal's cue about the resource reads as its success change;
        anything else, an unread cue included, is goal not reached."""
        goal = GOALS[intention.plan.goal_enum()]
        cue = (
            run.cues.filter(
                template=goal.success_template, resource__resource_id=intention.resource_id
            ).first()
            if run.outcome == CueRunOutcome.DONE.value
            else None
        )
        change = cue.change if cue is not None else None
        intention.checked_at = timezone.now()
        if change == goal.success_change.value:
            intention.state = IntentionState.SUCCEEDED.value
            intention.save(update_fields=["state", "checked_at"])
            self.tell(intention, f"reached its goal: {cue.summary if cue else ''}".strip())
            return
        seen = change or CueChange.UNKNOWN.value
        self.fail(intention, IntentionState.GOAL_NOT_REACHED, f"the re-check read {seen}")

    def sweep(self) -> int:
        """Hands to a person every sent intention whose goal check has not finished within
        `plans.goal_check_timeout_minutes`."""
        timeout = timedelta(minutes=settings.THRESHOLDS.plans.goal_check_timeout_minutes)
        stale = PlanIntention.objects.select_related("plan", "ticket").filter(
            state=IntentionState.SENT.value, sent_at__lt=timezone.now() - timeout
        )
        count = 0
        for intention in stale:
            self.fail(intention, IntentionState.GOAL_NOT_REACHED, "the goal check never finished")
            count += 1
        return count

    # ── telling people ──

    def fail(self, intention: PlanIntention, state: IntentionState, detail: str) -> None:
        """Records a failed intention under its reason and tells the ticket's people."""
        intention.state = state.value
        intention.reason_code = _FAILED[state].value
        intention.detail = detail[:1000]
        intention.checked_at = intention.checked_at or timezone.now()
        intention.save(update_fields=["state", "reason_code", "detail", "checked_at"])
        self.tell(intention, f"needs a person ({intention.reason_code}): {detail}")

    def tell(self, intention: PlanIntention, what: str) -> None:
        """The internal comment and the assignee's notice for an intention's outcome."""
        ticket: Ticket = intention.ticket
        text = f"Plan {intention.plan.code} v{intention.plan.version} on {intention.resource_id} {what}"
        try:
            comments.system(ticket, text, visibility=CommentVisibility.INTERNAL)
            notifier.emit(
                NotificationEvent.RUNBOOK_FINISHED,
                ticket,
                Notice(
                    message=text,
                    reason=intention.reason_code,
                    link=f"/tickets/{ticket.public_id}",
                    data={"intention": str(intention.id), "state": intention.state},
                ),
            )
        except Exception:  # noqa: BLE001 — the outcome is recorded; the notice is best effort
            logger.exception(
                "plans: telling %s of intention %s failed", ticket.public_id, intention.id
            )


intentions = Intentions()
