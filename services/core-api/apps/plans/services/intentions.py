"""What a ticket's handoff cues start: the guards, plan selection, shadow and live intentions, the
change a live one sends once, and the goal check after it (F23 BR-F23-04..11)."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.permissions import Caller
from apps.audit.models import AuditLog
from apps.infra.clients.backends import BackendUnavailable
from apps.infra.domain.changes import AUTOMATIC_FIX
from apps.infra.domain.vocabulary import CueChange, CueRunOutcome, InfraError, InfraOutcomeUnknown
from apps.infra.models import CueRun, TicketResource
from apps.infra.services.changes import InfraChanges
from apps.lifecycle.domain.vocabulary import TRIAGE_STATUSES
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.notifier import Notice, notifier
from apps.plans.domain.goals import GOALS
from apps.plans.domain.selection import Guards, Pick, select
from apps.plans.domain.vocabulary import IntentionMode, IntentionState, PlanState, Skip
from apps.plans.models import Plan, PlanIntention
from apps.plans.services.history import beliefs_of
from apps.plans.services.plans import plans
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

# What a failed intention's note says after the server's name.
_NEEDS_PERSON = {
    IntentionState.GOAL_NOT_REACHED: (
        "was sent {noun}, but it could not be confirmed running: {detail}. "
        "Check its status and logs."
    ),
    IntentionState.SEND_FAILED: "could not be {done}: {detail}. Please handle it.",
    IntentionState.OUTCOME_UNKNOWN: (
        "may have been {done}: {detail}. Check its status before you {verb} it yourself."
    ),
}

# What a goal check that did not succeed read, in words.
_SEEN = {
    CueChange.WORSE.value: "its state got worse",
    CueChange.UNKNOWN.value: "its status could not be read",
}


class Intentions:
    """Starts, records and checks the intentions a ticket's handoff cues call for."""

    # ── after the handoff cues ──

    def on_handoff_cues(self, run: CueRun) -> None:
        """Queues the plan check of a finished handoff run on commit; never undoes the run it
        follows."""
        try:
            from apps.plans import tasks

            run_id = str(run.id)
            transaction.on_commit(lambda: tasks.consider.delay(run_id), robust=True)
        except Exception:  # noqa: BLE001 — plans never undo the cue run they follow
            logger.exception("plans: queueing the plan check failed for run %s", run.id)

    def guards(self, run: CueRun, resource_ids: list[str]) -> Guards:
        """The facts the fixed safety guards read for `run`'s ticket, read now."""
        ticket = run.ticket
        oldest = timezone.now() - timedelta(minutes=settings.THRESHOLDS.plans.max_cue_age_minutes)
        return Guards(
            flag_live=rollout.is_live(FlagBranch.RUNBOOK_AUTO),
            ticket_open=ticket.resolved_at is None and ticket.status not in TRIAGE_STATUSES,
            held_by_security=ticket.is_held_by_security() or ticket.has_unsafe_text(),
            in_incident=ticket.incident_id is not None,
            first_handoff=ticket.reopened_count == 0
            and CueRun.objects.of_first_handoff().filter(pk=run.pk).exists(),
            cues_done=run.outcome == CueRunOutcome.DONE.value and run.transfer_id is not None,
            cues_fresh=run.finished_at is not None and run.finished_at >= oldest,
            recently_run=self.recently_run(resource_ids),
        )

    @staticmethod
    def recently_run(resource_ids: list[str]) -> frozenset[str]:
        """The resources a live intention was written for within `plans.recent_run_minutes`."""
        since = timezone.now() - timedelta(minutes=settings.THRESHOLDS.plans.recent_run_minutes)
        return PlanIntention.objects.recent_on(resource_ids, since)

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
        """Audits a selection that found two live picks, so none acted, and tells the ticket's
        people, once per run."""
        if AuditLog.objects.filter(
            event="plan_skipped", ticket_id=run.ticket_id, payload__cue_run=str(run.id)
        ).exists():
            return
        AuditLog.objects.record(
            "plan_skipped",
            actor_type="system",
            ticket_id=run.ticket_id,
            payload={"cue_run": str(run.id), "skip": skip.value},
        )
        live = Plan.objects.filter(state=PlanState.LIVE.value).select_related("made_live_by")
        self.notify(
            run.ticket,
            f"{AUTOMATIC_FIX}: nothing was done, because more than one plan or server matched. "
            f"Choose the server and fix it yourself. ({ReasonCode.PLAN_AMBIGUOUS.value})",
            ReasonCode.PLAN_AMBIGUOUS.value,
            {"cue_run": str(run.id), "skip": skip.value},
            NotificationEvent.PLAN_NEEDS_PERSON,
            tuple(p.made_live_by for p in live if p.made_live_by is not None),
        )

    def record(
        self, run: CueRun, plan: Plan, pick: Pick, mode: IntentionMode
    ) -> PlanIntention | None:
        """Writes the intention before anything acts; None when this run already has it, or a
        live one finds that another ticket's plan took the resource first."""
        resource_id = pick.resource.resource_id
        try:
            with transaction.atomic():
                if mode is IntentionMode.LIVE:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"plan:{resource_id}"]
                        )
                    if self.recently_run([resource_id]):
                        logger.info("plans: %s was taken by another ticket's plan", resource_id)
                        return None
                return PlanIntention.objects.create(
                    ticket=run.ticket,
                    plan=plan,
                    cue_run=run,
                    resource_id=resource_id,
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
        name = f"{plan.code} v{plan.version}"
        refused = plans.refusal(plan)
        if refused is not None:
            self.fail(intention, IntentionState.SEND_FAILED, refused)
            return
        assert plan.made_live_by is not None
        caller = Caller(user=plan.made_live_by, route="plans.act", method="TASK")
        try:
            changes = InfraChanges.for_plan(caller, ticket, name)
            changes.server_action(
                GOALS[plan.goal_enum()].change, intention.resource_id, ticket.public_id
            )
        except InfraOutcomeUnknown as e:
            self.fail(intention, IntentionState.OUTCOME_UNKNOWN, e.message)
            return
        except (InfraError, BackendUnavailable) as e:
            self.fail(intention, IntentionState.SEND_FAILED, str(e))
            return
        except Exception:  # noqa: BLE001 — a failed send reaches a person, never "fine"
            logger.exception("plans: %s on %s failed", name, ticket.public_id)
            self.fail(
                intention, IntentionState.SEND_FAILED, "something went wrong while sending it"
            )
            return
        if not self.move(intention, IntentionState.SENT, sent_at=timezone.now()):
            return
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
        if change == goal.success_change.value:
            if self.move(intention, IntentionState.SUCCEEDED, checked_at=timezone.now()):
                self.tell(intention, "is running again. Confirm with the customer, then resolve.")
            return
        seen = change or CueChange.UNKNOWN.value
        read = {CueChange.STILL.value: goal.unmet, **_SEEN}
        self.fail(
            intention, IntentionState.GOAL_NOT_REACHED, read.get(seen, f"the check read {seen}")
        )

    def sweep(self) -> int:
        """Hands to a person every live intention stuck past `plans.goal_check_timeout_minutes`:
        a sent one whose goal check never finished, and a pending one whose send never answered."""
        cutoff = timezone.now() - timedelta(
            minutes=settings.THRESHOLDS.plans.goal_check_timeout_minutes
        )
        stale = PlanIntention.objects.select_related("plan", "ticket")
        count = 0
        for intention in stale.filter(state=IntentionState.SENT.value, sent_at__lt=cutoff):
            count += self.fail(
                intention, IntentionState.GOAL_NOT_REACHED, "the goal check never finished"
            )
        for intention in stale.filter(
            mode=IntentionMode.LIVE.value,
            state=IntentionState.PENDING.value,
            created_at__lt=cutoff,
        ):
            count += self.fail(
                intention, IntentionState.OUTCOME_UNKNOWN, "the send never recorded an answer"
            )
        return count

    # ── telling people ──

    @staticmethod
    def move(intention: PlanIntention, state: IntentionState, **fields: object) -> bool:
        """Moves the intention on from the state it was read in; False when something else moved
        it first."""
        moved = PlanIntention.objects.filter(pk=intention.pk, state=intention.state).update(
            state=state.value, **fields
        )
        if moved:
            intention.state = state.value
            for name, value in fields.items():
                setattr(intention, name, value)
        return bool(moved)

    def fail(self, intention: PlanIntention, state: IntentionState, detail: str) -> bool:
        """Records a failed intention under its reason and tells the ticket's people; False when
        something else moved it first."""
        moved = self.move(
            intention,
            state,
            reason_code=_FAILED[state].value,
            detail=detail[:1000],
            checked_at=intention.checked_at or timezone.now(),
        )
        if moved:
            goal = GOALS[intention.plan.goal_enum()]
            self.tell(
                intention,
                _NEEDS_PERSON[state].format(
                    detail=detail, noun=goal.noun, done=goal.done, verb=goal.verb
                ),
                NotificationEvent.PLAN_NEEDS_PERSON,
            )
            if intention.plan.state == PlanState.LIVE.value:
                plans.pause_if_failing(intention.plan, intention.ticket)
        return moved

    def tell(
        self,
        intention: PlanIntention,
        what: str,
        event: NotificationEvent = NotificationEvent.RUNBOOK_FINISHED,
    ) -> None:
        """The internal comment and the notice for an intention's outcome; one that needs a person
        also reaches the team lead and the person who turned the plan live."""
        plan = intention.plan
        self.notify(
            intention.ticket,
            f"{AUTOMATIC_FIX}: {self.server_name(intention)} {what} "
            f"({' · '.join(filter(None, [f'{plan.code} v{plan.version}', intention.reason_code]))})",
            intention.reason_code,
            {"intention": str(intention.id), "state": intention.state},
            event,
            (plan.made_live_by,) if plan.made_live_by is not None else (),
        )

    @staticmethod
    def server_name(intention: PlanIntention) -> str:
        """The server's name as the ticket's cue run read it, or its ID."""
        found = TicketResource.objects.filter(
            run_id=intention.cue_run_id, resource_id=intention.resource_id
        ).first()
        return found.name if found is not None and found.name else intention.resource_id

    @staticmethod
    def notify(
        ticket: Ticket,
        text: str,
        reason: str,
        data: dict[str, str],
        event: NotificationEvent,
        subjects: tuple[User, ...],
    ) -> None:
        """An internal comment on the ticket and `event`'s notice."""
        try:
            comments.system(ticket, text, visibility=CommentVisibility.INTERNAL)
            notifier.emit(
                event,
                ticket,
                Notice(
                    message=text,
                    reason=reason,
                    link=f"/tickets/{ticket.public_id}",
                    data=data,
                    subjects=subjects,
                ),
            )
        except Exception:  # noqa: BLE001 — the outcome is recorded; the notice is best effort
            logger.exception("plans: telling %s failed", ticket.public_id)


intentions = Intentions()
