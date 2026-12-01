"""Built-in subscriber wiring for the domain event bus (F19, ADR-0063)."""

from __future__ import annotations

from apps.events.services.bus import Event, EventPhase, event_bus
from apps.notifications.domain.vocabulary import NotificationEvent


def _sla_on_moved(event: Event) -> None:
    if event.ticket is None or event.transfer is None:
        return
    from apps.sla.services.clocks import sla_clocks

    sla_clocks.on_status_entered(event.ticket, event.transfer)


def _requester_notices_on_moved(event: Event) -> None:
    if event.ticket is None or event.transfer is None:
        return
    from apps.requester.services.notices import ticket_notices

    ticket_notices.on_status_entered(event.ticket, event.transfer)


def _infra_cues_on_moved(event: Event) -> None:
    if event.ticket is None or event.transfer is None:
        return
    from apps.infra.services.cues import cues

    cues.on_status_entered(event.ticket, event.transfer)


def _notifications_deliver(event: Event) -> None:
    from apps.notifications.services.notifier import notifier

    notifier.deliver(event)


def _event_rules_on_event(event: Event) -> None:
    if event.ticket is None:
        return
    from apps.lifecycle.services.event_rules import event_rules

    event_rules.handle_event(event)


def register_subscribers() -> None:
    """Registers all built-in in-transaction and after-commit subscribers idempotently."""
    event_bus.subscribe(
        NotificationEvent.TICKET_MOVED,
        _sla_on_moved,
        phase=EventPhase.IN_TXN,
        name="sla.on_status_entered",
    )
    event_bus.subscribe(
        NotificationEvent.TICKET_MOVED,
        _requester_notices_on_moved,
        phase=EventPhase.IN_TXN,
        name="requester.on_status_entered",
    )
    event_bus.subscribe(
        NotificationEvent.TICKET_MOVED,
        _infra_cues_on_moved,
        phase=EventPhase.IN_TXN,
        name="infra.cues.on_status_entered",
    )
    event_bus.subscribe(
        "*",
        _notifications_deliver,
        phase=EventPhase.IN_TXN,
        name="notifications.deliver",
    )
    event_bus.subscribe(
        "*",
        _event_rules_on_event,
        phase=EventPhase.AFTER_COMMIT,
        name="lifecycle.event_rules",
    )
