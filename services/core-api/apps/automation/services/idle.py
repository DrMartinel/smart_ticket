"""Idle timers, set by a workflow admin with a reason, and the sweep that raises ticket.idle once a
ticket has sat a timer's business minutes in its status, once per stay (F18 UC-F18-02)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.automation.domain.errors import AutomationError
from apps.automation.domain.vocabulary import AutomationRefusal
from apps.automation.models import AutomationIdleNotice, AutomationIdleTimer
from apps.lifecycle.models import Transfer, Workflow
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.notifier import Notice, notifier
from apps.sla.domain.business_time import BusinessCalendar, parse_hours
from apps.sla.models import Calendar
from apps.sla.services.clocks import holidays_of
from apps.tickets.models import Ticket

logger = logging.getLogger(__name__)


class IdleTimers:
    """Sets idle timers and raises ticket.idle for the tickets past them."""

    def create(
        self,
        actor: User,
        *,
        workflow_id: uuid.UUID,
        status_key: str,
        business_minutes: int,
        reason: str,
    ) -> AutomationIdleTimer:
        """A timer on one status of one workflow."""
        reason = self.reason_of(reason)
        workflow = Workflow.objects.filter(pk=workflow_id).first()
        if workflow is None or not workflow.statuses.filter(key=status_key).exists():
            raise AutomationError(
                422,
                AutomationRefusal.TIMER_STATUS_UNKNOWN,
                f"the workflow has no status {status_key!r}",
            )
        try:
            with transaction.atomic():
                timer = AutomationIdleTimer.objects.create(
                    workflow=workflow,
                    status_key=status_key,
                    business_minutes=business_minutes,
                    changed_by=actor,
                    change_reason=reason,
                )
        except IntegrityError as e:
            raise AutomationError(
                409, AutomationRefusal.TIMER_EXISTS, "that timer exists already"
            ) from e
        self.audit("automation_idle_timer_created", actor, timer, reason)
        return timer

    def set_active(
        self, actor: User, timer_id: uuid.UUID, *, active: bool, reason: str
    ) -> AutomationIdleTimer:
        """Turns a timer on or off."""
        reason = self.reason_of(reason)
        timer = AutomationIdleTimer.objects.filter(pk=timer_id).first()
        if timer is None:
            raise AutomationError(404, AutomationRefusal.TIMER_NOT_FOUND, f"no timer {timer_id}")
        timer.is_active, timer.changed_by, timer.change_reason = active, actor, reason
        timer.save(update_fields=["is_active", "changed_by", "change_reason", "updated_at"])
        self.audit("automation_idle_timer_changed", actor, timer, reason, active=active)
        return timer

    # ── the sweep ──

    def sweep(self, now: datetime | None = None) -> dict[str, int]:
        """Raises ticket.idle for each ticket past an active timer it hasn't been raised for in
        this stay; a ticket that fails is audited and skipped."""
        now = now or timezone.now()
        counts = {"raised": 0, "failed": 0}
        for timer in AutomationIdleTimer.objects.active().select_related("workflow"):
            tickets = Ticket.objects.filter(
                workflow_status__workflow=timer.workflow, workflow_status__key=timer.status_key
            ).select_related("team__calendar", "workflow_status")
            for ticket in tickets:
                try:
                    with transaction.atomic():
                        if self.raise_if_idle(timer, ticket, now):
                            counts["raised"] += 1
                except Exception:  # noqa: BLE001 — one ticket never stops the sweep
                    logger.exception("automation: idle sweep of %s failed", ticket.public_id)
                    counts["failed"] += 1
                    AuditLog.objects.record(
                        "automation_idle_sweep_failed",
                        actor_type="system",
                        ticket_id=ticket.id,
                        payload={"timer": str(timer.id)},
                    )
        return counts

    def raise_if_idle(self, timer: AutomationIdleTimer, ticket: Ticket, now: datetime) -> bool:
        """Whether ticket.idle was raised for the ticket's current stay under `timer`."""
        entered = (
            Transfer.objects.filter(
                ticket=ticket,
                after_status_id=ticket.workflow_status_id,
                committed_at__isnull=False,
            )
            .order_by("-committed_at")
            .first()
        )
        if entered is None or entered.committed_at is None:
            return False
        if AutomationIdleNotice.objects.filter(
            timer=timer, ticket=ticket, transfer=entered
        ).exists():
            return False
        if (
            self.calendar_of(ticket).elapsed(entered.committed_at, now)
            < timer.business_minutes * 60
        ):
            return False
        AutomationIdleNotice.objects.create(timer=timer, ticket=ticket, transfer=entered)
        notifier.emit(
            NotificationEvent.TICKET_IDLE,
            ticket,
            Notice(
                data={
                    "timer": str(timer.id),
                    "status": timer.status_key,
                    "business_minutes": timer.business_minutes,
                    "entered_at": entered.committed_at.isoformat().replace("+00:00", "Z"),
                }
            ),
            event_id=uuid.uuid5(uuid.NAMESPACE_URL, f"idle:{timer.id}:{entered.id}"),
        )
        return True

    def calendar_of(self, ticket: Ticket) -> BusinessCalendar:
        """The ticket's team's calendar, else the default one; every second without one."""
        team = ticket.team
        calendar = (
            team.calendar
            if team is not None and team.calendar_id is not None
            else Calendar.objects.filter(is_default=True).first()
        )
        if calendar is None:
            return BusinessCalendar(ZoneInfo("UTC"), {}, frozenset(), is_24x7=True)
        return BusinessCalendar(
            ZoneInfo(calendar.timezone),
            parse_hours(calendar.working_hours),
            holidays_of(calendar.id),
        )

    def reason_of(self, given: str | None) -> str:
        reason = (given or "").strip()
        if not reason:
            raise AutomationError(
                422, AutomationRefusal.REASON_REQUIRED, "say why the idle timer changes"
            )
        return reason

    def audit(
        self, event: str, actor: User, timer: AutomationIdleTimer, reason: str, **extra: object
    ) -> None:
        AuditLog.objects.record(
            event,
            actor_type="human",
            actor_id=actor.id,
            payload={
                "timer": str(timer.id),
                "workflow": timer.workflow.name,
                "status": timer.status_key,
                "business_minutes": timer.business_minutes,
                "reason": reason,
                **extra,
            },
        )


idle_timers = IdleTimers()
