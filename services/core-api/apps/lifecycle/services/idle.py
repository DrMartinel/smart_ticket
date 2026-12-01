"""Workflow idle timers: raise `ticket.idle` on the event bus once a ticket has sat N business
minutes in a workflow status (once per stay by default, or repeating every N minutes when
`repeat=True`) (F19)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.events.services.bus import Event, event_bus
from apps.lifecycle.domain.errors import IdleTimerError
from apps.lifecycle.domain.vocabulary import IdleTimerRefusal
from apps.lifecycle.models import IdleNotice, IdleTimer, Transfer, Workflow
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.sla.domain.business_time import BusinessCalendar, parse_hours
from apps.sla.models import Calendar
from apps.sla.services.clocks import holidays_of
from apps.tickets.models import Ticket

logger = logging.getLogger(__name__)


class IdleTimers:
    """Configures workflow idle timers and raises `ticket.idle` for tickets past them."""

    def list_for_workflow(self, workflow_id: uuid.UUID) -> list[IdleTimer]:
        return list(
            IdleTimer.objects.filter(workflow_id=workflow_id)
            .select_related("workflow", "changed_by")
            .order_by("status_key", "business_minutes")
        )

    def create(
        self,
        actor: User,
        *,
        workflow_id: uuid.UUID,
        status_key: str,
        business_minutes: int,
        repeat: bool = False,
        reason: str,
    ) -> IdleTimer:
        reason = self.reason_of(reason)
        workflow = Workflow.objects.filter(pk=workflow_id).first()
        if workflow is None or not workflow.statuses.filter(key=status_key).exists():
            raise IdleTimerError(
                422,
                IdleTimerRefusal.STATUS_UNKNOWN,
                f"the workflow has no status {status_key!r}",
            )
        try:
            with transaction.atomic():
                timer = IdleTimer.objects.create(
                    workflow=workflow,
                    status_key=status_key,
                    business_minutes=business_minutes,
                    repeat=repeat,
                    changed_by=actor,
                    change_reason=reason,
                )
                self.audit("lifecycle_idle_timer_created", actor, timer, reason, repeat=repeat)
        except IntegrityError as exc:
            raise IdleTimerError(
                409, IdleTimerRefusal.EXISTS, "that idle timer already exists"
            ) from exc
        return timer

    def set_active(
        self,
        actor: User,
        timer_id: uuid.UUID,
        *,
        active: bool | None = None,
        repeat: bool | None = None,
        reason: str,
    ) -> IdleTimer:
        reason = self.reason_of(reason)
        with transaction.atomic():
            timer = IdleTimer.objects.select_related("workflow").filter(pk=timer_id).first()
            if timer is None:
                raise IdleTimerError(404, IdleTimerRefusal.NOT_FOUND, f"no idle timer {timer_id}")
            if active is not None:
                timer.is_active = active
            if repeat is not None:
                timer.repeat = repeat
            timer.changed_by, timer.change_reason = actor, reason
            timer.save(
                update_fields=["is_active", "repeat", "changed_by", "change_reason", "updated_at"]
            )
            self.audit(
                "lifecycle_idle_timer_changed",
                actor,
                timer,
                reason,
                active=timer.is_active,
                repeat=timer.repeat,
            )
        return timer

    def delete(self, actor: User, timer_id: uuid.UUID, *, reason: str) -> None:
        reason = self.reason_of(reason)
        with transaction.atomic():
            timer = IdleTimer.objects.select_related("workflow").filter(pk=timer_id).first()
            if timer is None:
                raise IdleTimerError(404, IdleTimerRefusal.NOT_FOUND, f"no idle timer {timer_id}")
            self.audit("lifecycle_idle_timer_deleted", actor, timer, reason)
            timer.delete()

    # ── sweep ──

    def sweep(self, now: datetime | None = None) -> dict[str, int]:
        """Raises `ticket.idle` on the event bus for each ticket past an active timer."""
        now = now or timezone.now()
        counts = {"raised": 0, "failed": 0}
        for timer in IdleTimer.objects.active().select_related("workflow"):
            tickets = Ticket.objects.filter(
                workflow_status__workflow=timer.workflow, workflow_status__key=timer.status_key
            ).select_related("team__calendar", "workflow_status")
            for ticket in tickets:
                try:
                    with transaction.atomic():
                        if self.raise_if_idle(timer, ticket, now):
                            counts["raised"] += 1
                except Exception:  # noqa: BLE001 — one ticket never stops the sweep
                    logger.exception("lifecycle: idle sweep of %s failed", ticket.public_id)
                    counts["failed"] += 1
                    AuditLog.objects.record(
                        "lifecycle_idle_sweep_failed",
                        actor_type="system",
                        ticket_id=ticket.id,
                        payload={"timer": str(timer.id)},
                    )
        return counts

    def raise_if_idle(self, timer: IdleTimer, ticket: Ticket, now: datetime) -> bool:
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
        elapsed_sec = self.calendar_of(ticket).elapsed(entered.committed_at, now)
        interval_sec = timer.business_minutes * 60
        if elapsed_sec < interval_sec:
            return False

        last_occ = (
            IdleNotice.objects.filter(timer=timer, ticket=ticket, transfer=entered).aggregate(
                max_occ=Max("occurrence")
            )["max_occ"]
            or 0
        )
        if not timer.repeat:
            if last_occ >= 1:
                return False
            next_occ = 1
        else:
            due_occ = int(elapsed_sec // interval_sec)
            if due_occ <= last_occ:
                return False
            next_occ = due_occ

        try:
            with transaction.atomic():
                IdleNotice.objects.create(
                    timer=timer, ticket=ticket, transfer=entered, occurrence=next_occ
                )
        except IntegrityError:
            return False
        key = (
            f"idle:{timer.id}:{entered.id}"
            if next_occ == 1
            else f"idle:{timer.id}:{entered.id}:{next_occ}"
        )
        event_bus.publish(
            Event(
                name=NotificationEvent.TICKET_IDLE,
                ticket=ticket,
                event_id=uuid.uuid5(uuid.NAMESPACE_URL, key),
                data={
                    "timer": str(timer.id),
                    "status": timer.status_key,
                    "business_minutes": timer.business_minutes,
                    "occurrence": next_occ,
                    "entered_at": entered.committed_at.isoformat().replace("+00:00", "Z"),
                },
            )
        )
        return True

    def calendar_of(self, ticket: Ticket) -> BusinessCalendar:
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
            raise IdleTimerError(
                422, IdleTimerRefusal.REASON_REQUIRED, "say why the idle timer changes"
            )
        return reason

    def audit(
        self, event: str, actor: User, timer: IdleTimer, reason: str, **extra: object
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


# --- idle timers ---

idle_timers = IdleTimers()
