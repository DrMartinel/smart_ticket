"""The ticket events only webhook subscribers get: every status change, handoffs, workflow changes,
blocks, escalations, priority and custom field changes, internal notes (F18 step 1)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from django.db import transaction

from apps.audit.models import AuditLog
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.notifier import Notice, notifier

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.tickets.models import Ticket, TicketComment

logger = logging.getLogger(__name__)


class TicketEvents:
    """Emits the subscriber-only ticket events after the change that raises them."""

    def handed_off(self, ticket_id: uuid.UUID, trigger: str) -> None:
        """`ticket.handed_off` for a handed-off ticket now in its workflow and with a team, from
        its stored row; nothing for one left without a team. A failure is audited and never
        reaches the assignment."""
        from apps.tickets.models import Ticket as TicketModel

        try:
            with transaction.atomic():
                ticket = TicketModel.objects.select_related("assigned_to", "customer").get(
                    pk=ticket_id
                )
                if ticket.team_id is None:
                    return
                self.emit(
                    NotificationEvent.TICKET_HANDED_OFF,
                    ticket,
                    f"handed_off:{ticket.version}",
                    {"trigger": trigger, "status": ticket.status},
                )
        except Exception:  # noqa: BLE001 — an event never undoes the assignment that raised it
            logger.exception("notifications: handed_off for %s failed", ticket_id)
            AuditLog.objects.record(
                "notification_emit_failed",
                actor_type="system",
                ticket_id=ticket_id,
                payload={"event": NotificationEvent.TICKET_HANDED_OFF.value},
            )

    def priority_changed(self, ticket: Ticket, before: str | None, actor: User | None) -> None:
        """`ticket.priority_changed` for a person's or system's change."""
        self.emit(
            NotificationEvent.TICKET_PRIORITY_CHANGED,
            ticket,
            f"priority:{ticket.version}",
            {"from": before, "to": ticket.priority, "by": actor.username if actor else "system"},
        )

    def fields_changed(
        self, ticket: Ticket, names: Iterable[str], actor: User | None, *, key: str
    ) -> None:
        """`ticket.field_changed` for one write that changed custom field values."""
        self.emit(
            NotificationEvent.TICKET_FIELD_CHANGED,
            ticket,
            f"fields:{key}",
            {"fields": sorted(names), "by": actor.username if actor else "system"},
        )

    def internal_note(self, ticket: Ticket, comment: TicketComment) -> None:
        """`ticket.internal_note` for a visible staff internal note."""
        author = comment.author
        self.emit(
            NotificationEvent.TICKET_INTERNAL_NOTE,
            ticket,
            f"note:{comment.id}",
            {"comment": str(comment.id), "author": author.username if author else "system"},
        )

    def emit(
        self, event: NotificationEvent, ticket: Ticket, key: str, data: Mapping[str, object]
    ) -> None:
        notifier.emit(
            event,
            ticket,
            Notice(data=dict(data)),
            event_id=uuid.uuid5(uuid.NAMESPACE_URL, f"{ticket.id}:{key}"),
        )


# --- the ticket events service ---

ticket_events = TicketEvents()
