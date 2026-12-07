"""The v1 JSON a webhook subscriber gets for an event: the event, its data and a masked snapshot of
its ticket (BR-F4-06, F18 FR-F18-002)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from apps.lifecycle.models import TicketFieldValue, WorkflowStatus
from apps.notifications.domain.vocabulary import NotificationEvent

if TYPE_CHECKING:
    from apps.tickets.models import Ticket

VERSION = 1


@dataclass(frozen=True)
class WebhookPayload:
    """One event as its subscribers read it."""

    event: NotificationEvent
    event_id: uuid.UUID
    occurred_at: datetime
    ticket: Ticket | None
    data: dict[str, Any]

    def body(self) -> str:
        """The payload as JSON."""
        from apps.events.services.bus import current_event_context

        return json.dumps(
            {
                "event": self.event.value,
                "version": VERSION,
                "event_id": str(self.event_id),
                "occurred_at": self.occurred_at.isoformat().replace("+00:00", "Z"),
                "hops": current_event_context().depth,
                "ticket": None if self.ticket is None else self.snapshot(self.ticket),
                "data": self.data,
            },
            ensure_ascii=False,
        )

    def snapshot(self, ticket: Ticket) -> dict[str, Any]:
        """The ticket's masked state; no subject or field values when its text is withheld, no
        proposed field."""
        held = ticket.is_held_by_security()
        withheld = held or ticket.has_unsafe_text()
        status = WorkflowStatus.objects.of_ticket(ticket)
        decision = ticket.routing_decisions.order_by("-decided_at").first()
        customer = ticket.customer
        return {
            "id": ticket.public_id,
            "subject": None if withheld else ticket.subject_masked,
            "status": ticket.status,
            "status_kind": status.kind if status else None,
            "workflow": status.workflow.name if status else None,
            "workflow_id": str(status.workflow_id) if status else None,
            "category": ticket.primary_tag,
            "tags": ticket.tag_slugs,
            "priority": ticket.priority,
            "assigned_team": ticket.assigned_team,
            "assignee": ticket.assigned_to.username if ticket.assigned_to else None,
            "customer_tier": customer.tier if customer is not None else None,
            "routing": None
            if decision is None
            else {
                "branch": decision.branch,
                "reason_code": decision.reason_code,
                "held_back": decision.was_held_back(),
            },
            "sla_due_at": ticket.sla_due_at.isoformat().replace("+00:00", "Z")
            if ticket.sla_due_at
            else None,
            "fields": None if withheld else TicketFieldValue.objects.by_name(ticket),
            "updated_version": ticket.version,
            "held_by_security": held,
            "text_withheld": withheld,
        }
