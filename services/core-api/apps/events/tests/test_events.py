"""Tests for apps/events: transactional domain_events log, savepoint isolation, after-commit
dispatch, rollback safety, and retention purge (F19, ADR-0063)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events import tasks as event_tasks
from apps.events.models import DomainEvent
from apps.events.services.bus import Event, EventPhase, event_bus
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def _ticket(user) -> Ticket:
    return Ticket.objects.create(
        public_id=f"TKT-EV-{uuid.uuid4().hex[:6]}",
        subject_masked="Need help",
        body_masked="Details about an issue",
        reporter=user,
    )


def test_publish_writes_domain_event_and_isolates_failing_in_txn_subscriber(employee_user):
    ticket = _ticket(employee_user)
    ran: list[str] = []

    def broken(ev: Event) -> None:
        with connection.cursor() as cur:
            cur.execute("SELECT 1/0")

    def after_broken(ev: Event) -> None:
        ran.append(ev.name.value)

    event_bus.subscribe(
        NotificationEvent.TICKET_RECEIVED, broken, phase=EventPhase.IN_TXN, name="test.broken"
    )
    event_bus.subscribe(
        NotificationEvent.TICKET_RECEIVED,
        after_broken,
        phase=EventPhase.IN_TXN,
        name="test.after_broken",
    )
    try:
        with transaction.atomic():
            row = event_bus.publish(
                Event(name=NotificationEvent.TICKET_RECEIVED, ticket=ticket, data={"x": 1})
            )
        assert row is not None
        assert DomainEvent.objects.filter(pk=row.id, name="ticket.received").exists()
        assert ran == ["ticket.received"]
        assert AuditLog.objects.filter(
            event="event_subscriber_failed", payload__subscriber="test.broken"
        ).exists()
    finally:
        event_bus.unsubscribe("test.broken")
        event_bus.unsubscribe("test.after_broken")


def test_rolled_back_transaction_never_dispatches_after_commit(employee_user, monkeypatch):
    ticket = _ticket(employee_user)
    queued: list[uuid.UUID] = []
    monkeypatch.setattr(event_bus, "queue_dispatch", lambda eid: queued.append(eid))

    with pytest.raises(RuntimeError, match="abort"):
        with transaction.atomic():
            event_bus.publish(Event(name=NotificationEvent.TICKET_RECEIVED, ticket=ticket))
            raise RuntimeError("abort")

    assert queued == []
    assert not DomainEvent.objects.filter(ticket=ticket).exists()


def test_purge_deletes_events_older_than_retention_days(employee_user):
    ticket = _ticket(employee_user)
    old = DomainEvent.objects.create(
        name=NotificationEvent.TICKET_RECEIVED.value,
        ticket=ticket,
        occurred_at=timezone.now() - timedelta(days=120),
    )
    fresh = DomainEvent.objects.create(
        name=NotificationEvent.TICKET_RECEIVED.value,
        ticket=ticket,
        occurred_at=timezone.now() - timedelta(days=10),
    )

    deleted = event_bus.purge()
    assert deleted >= 1
    assert not DomainEvent.objects.filter(pk=old.id).exists()
    assert DomainEvent.objects.filter(pk=fresh.id).exists()


def test_dispatch_sets_dispatched_at_and_propagates_depth_and_cause(employee_user):
    ticket = _ticket(employee_user)
    row = DomainEvent.objects.create(
        name=NotificationEvent.TICKET_RECEIVED.value,
        ticket=ticket,
        depth=2,
        data={"k": "v"},
    )
    nested_event_id: list[uuid.UUID] = []

    def sub(ev: Event) -> None:
        nested = event_bus.publish(
            Event(name=NotificationEvent.TICKET_MOVED, ticket=ev.ticket, data={"from": "dispatch"})
        )
        assert nested is not None
        nested_event_id.append(nested.id)

    event_bus.subscribe(
        NotificationEvent.TICKET_RECEIVED, sub, phase=EventPhase.AFTER_COMMIT, name="test.nested"
    )
    try:
        assert event_bus.dispatch(row.id) is True
        row.refresh_from_db()
        assert row.dispatched_at is not None
        assert len(nested_event_id) == 1
        child = DomainEvent.objects.get(pk=nested_event_id[0])
        assert child.depth == 3
        assert child.cause == row.id
        # Unknown event ID returns False cleanly.
        assert event_bus.dispatch(uuid.uuid4()) is False
    finally:
        event_bus.unsubscribe("test.nested")


def test_dispatch_task_retries_then_audits_on_exhausted_database_error(monkeypatch, settings):
    eid = str(uuid.uuid4())
    retry_calls: list[dict] = []

    def boom(_event_id):
        raise DatabaseError("db down")

    monkeypatch.setattr(event_bus, "dispatch", boom)

    class RetrySentinel(Exception):
        pass

    def fake_retry(*, exc=None, countdown=None, max_retries=None):
        retry_calls.append({"countdown": countdown, "max_retries": max_retries})
        raise RetrySentinel()

    monkeypatch.setattr(event_tasks.dispatch, "retry", fake_retry)

    # First attempt (retries=0): schedules retry with exponential backoff.
    from celery.app.task import Context

    event_tasks.dispatch.request_stack.push(Context(retries=0))
    try:
        with pytest.raises(RetrySentinel):
            event_tasks.dispatch.run(eid)
    finally:
        event_tasks.dispatch.request_stack.pop()
    assert len(retry_calls) == 1
    assert retry_calls[0]["max_retries"] == settings.THRESHOLDS.events.dispatch_attempts - 1

    # Final attempt: audits `event_dispatch_failed` and re-raises DatabaseError.
    event_tasks.dispatch.request_stack.push(
        Context(retries=settings.THRESHOLDS.events.dispatch_attempts - 1)
    )
    try:
        with pytest.raises(DatabaseError, match="db down"):
            event_tasks.dispatch.run(eid)
    finally:
        event_tasks.dispatch.request_stack.pop()
    assert AuditLog.objects.filter(
        event="event_dispatch_failed", payload__event_id=eid
    ).exists()
