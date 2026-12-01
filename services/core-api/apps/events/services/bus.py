"""In-process event bus with transactional domain_events log and after-commit dispatch (F19, ADR-0063)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events.models import DomainEvent
from apps.notifications.domain.vocabulary import NotificationEvent

if TYPE_CHECKING:
    from apps.lifecycle.models import Transfer
    from apps.notifications.services.notifier import Notice
    from apps.tickets.models import Ticket

logger = logging.getLogger(__name__)


class EventPhase(StrEnum):
    IN_TXN = "in_txn"
    AFTER_COMMIT = "after_commit"


@dataclass(frozen=True)
class EventContext:
    depth: int = 0
    cause: uuid.UUID | None = None


_current_context: ContextVar[EventContext] = ContextVar("event_context", default=EventContext())


@contextmanager
def event_context(*, depth: int, cause: uuid.UUID | None = None) -> Iterator[None]:
    """Sets the event chain depth and parent cause for any events published inside this block."""
    token = _current_context.set(EventContext(depth=depth, cause=cause))
    try:
        yield
    finally:
        _current_context.reset(token)


def current_event_context() -> EventContext:
    return _current_context.get()


@dataclass(frozen=True)
class Event:
    """One named domain event passing through the bus."""

    name: NotificationEvent
    ticket: Ticket | None = None
    data: dict[str, Any] = field(default_factory=dict)
    event_id: uuid.UUID = field(default_factory=uuid.uuid4)
    version: int = 1
    depth: int | None = None
    cause: uuid.UUID | None = None
    actor_type: str = "system"
    actor_id: uuid.UUID | None = None
    occurred_at: datetime = field(default_factory=timezone.now)
    # In-transaction only: transient context for in-txn subscribers; never stored in domain_events.
    notice: Notice | None = None
    transfer: Transfer | None = None
    # Suppresses workflow event-rule evaluation for this emission (e.g., system notes).
    suppress_auto_transitions: bool = False


type EventHandler = Callable[[Event], None]
type EventTarget = NotificationEvent | Literal["*"]


@dataclass(frozen=True)
class Subscription:
    target: EventTarget
    phase: EventPhase
    name: str
    handler: EventHandler


class EventBus:
    """Publishes domain events into `domain_events`, runs in-txn subscribers in isolated
    savepoints, and queues after-commit subscribers once the transaction commits."""

    def __init__(self) -> None:
        self._subscriptions: list[Subscription] = []

    def subscribe(
        self,
        target: EventTarget,
        handler: EventHandler,
        *,
        phase: EventPhase,
        name: str,
    ) -> None:
        """Registers `handler` idempotently by `(target, phase, name)`."""
        for i, existing in enumerate(self._subscriptions):
            if (existing.target, existing.phase, existing.name) == (target, phase, name):
                self._subscriptions[i] = Subscription(target, phase, name, handler)
                return
        self._subscriptions.append(Subscription(target, phase, name, handler))

    def unsubscribe(self, name: str) -> None:
        self._subscriptions = [s for s in self._subscriptions if s.name != name]

    def matching(self, event_name: NotificationEvent, phase: EventPhase) -> list[Subscription]:
        """Specific-event subscribers first, then wildcard `*` subscribers, preserving registration order."""
        specific = [s for s in self._subscriptions if s.phase is phase and s.target == event_name]
        wildcard = [s for s in self._subscriptions if s.phase is phase and s.target == "*"]
        return specific + wildcard

    def publish(self, event: Event) -> DomainEvent | None:
        """Persists `event` in the current transaction, runs in-txn subscribers in savepoints,
        and schedules after-commit dispatch."""
        ctx = current_event_context()
        depth = ctx.depth if event.depth is None else event.depth
        cause = ctx.cause if event.cause is None else event.cause
        resolved = Event(
            name=event.name,
            ticket=event.ticket,
            data=dict(event.data),
            event_id=event.event_id,
            version=event.version,
            depth=depth,
            cause=cause,
            actor_type=event.actor_type,
            actor_id=event.actor_id,
            occurred_at=event.occurred_at,
            notice=event.notice,
            transfer=event.transfer,
            suppress_auto_transitions=event.suppress_auto_transitions,
        )

        row = self._record(resolved)

        for sub in self.matching(resolved.name, EventPhase.IN_TXN):
            try:
                with transaction.atomic():
                    sub.handler(resolved)
            except Exception as exc:  # noqa: BLE001 — BR-F19-02: isolated savepoint
                logger.exception(
                    "events: in-txn subscriber %s failed for %s (%s)",
                    sub.name,
                    resolved.name.value,
                    resolved.event_id,
                )
                self._audit_failure(sub.name, resolved, exc)

        if (
            row is not None
            and not resolved.suppress_auto_transitions
            and self.matching(resolved.name, EventPhase.AFTER_COMMIT)
        ):
            event_id = row.id

            def _schedule() -> None:
                self.queue_dispatch(event_id)

            transaction.on_commit(_schedule, robust=True)

        return row

    def _record(self, event: Event) -> DomainEvent | None:
        try:
            with transaction.atomic():
                row, _ = DomainEvent.objects.get_or_create(
                    id=event.event_id,
                    defaults={
                        "name": event.name.value,
                        "version": event.version,
                        "ticket_id": event.ticket.id if event.ticket is not None else None,
                        "data": event.data,
                        "depth": event.depth or 0,
                        "cause": event.cause,
                        "actor_type": event.actor_type,
                        "actor_id": event.actor_id,
                        "occurred_at": event.occurred_at,
                    },
                )
                return row
        except IntegrityError:
            return DomainEvent.objects.filter(pk=event.event_id).first()
        except Exception as exc:  # noqa: BLE001 — recording failure never breaks caller
            logger.exception("events: recording %s (%s) failed", event.name.value, event.event_id)
            self._audit_failure("domain_events.record", event, exc)
            return None

    def queue_dispatch(self, event_id: uuid.UUID) -> None:
        from apps.events import tasks

        tasks.dispatch.delay(str(event_id))

    def dispatch(self, event_id: uuid.UUID) -> bool:
        """Runs all after-commit subscribers for the committed `DomainEvent` `event_id`."""
        row = (
            DomainEvent.objects.select_related(
                "ticket",
                "ticket__workflow_status",
                "ticket__workflow_status__workflow",
                "ticket__assigned_to",
                "ticket__customer",
                "ticket__team",
            )
            .filter(pk=event_id)
            .first()
        )
        if row is None:
            return False
        try:
            name = NotificationEvent(row.name)
        except ValueError:
            logger.warning("events: unknown event name %r on %s", row.name, row.id)
            return False
        event = Event(
            name=name,
            ticket=row.ticket,
            data=dict(row.data or {}),
            event_id=row.id,
            version=row.version,
            depth=row.depth,
            cause=row.cause,
            actor_type=row.actor_type,
            actor_id=row.actor_id,
            occurred_at=row.occurred_at,
        )
        with event_context(depth=row.depth + 1, cause=row.id):
            for sub in self.matching(name, EventPhase.AFTER_COMMIT):
                sub.handler(event)
        DomainEvent.objects.filter(pk=row.id, dispatched_at__isnull=True).update(
            dispatched_at=timezone.now()
        )
        return True

    def purge(self, now: datetime | None = None) -> int:
        """Deletes `domain_events` older than `events.retention_days` (FR-F19-009)."""
        now = now or timezone.now()
        cutoff = now - timedelta(days=settings.THRESHOLDS.events.retention_days)
        deleted, _ = DomainEvent.objects.filter(occurred_at__lt=cutoff).delete()
        return deleted

    def _audit_failure(self, subscriber: str, event: Event, exc: Exception) -> None:
        try:
            with transaction.atomic():
                AuditLog.objects.record(
                    "event_subscriber_failed",
                    actor_type="system",
                    ticket_id=event.ticket.id if event.ticket is not None else None,
                    payload={
                        "subscriber": subscriber,
                        "event": event.name.value,
                        "event_id": str(event.event_id),
                        "error": f"{type(exc).__name__}: {exc}"[:300],
                    },
                )
        except Exception:  # noqa: BLE001 — audit itself failing must not escape
            logger.exception("events: auditing failure of %s failed", subscriber)


    def audit_dispatch_failed(self, event_id: str, exc: Exception) -> None:
        """Records an `event_dispatch_failed` audit row when dispatch retries are exhausted."""
        try:
            with transaction.atomic():
                AuditLog.objects.record(
                    "event_dispatch_failed",
                    actor_type="system",
                    payload={"event_id": event_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
                )
        except Exception:  # noqa: BLE001 — audit failure must not mask the dispatch error
            logger.exception("events: auditing dispatch failure of %s failed", event_id)


# --- event bus ---

event_bus = EventBus()
