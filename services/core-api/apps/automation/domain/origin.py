"""Who an automation request comes from and what it names (F18, ADR-0062)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class AutomationOrigin:
    """The principal behind an automation request, the event it reacts to and its key."""

    principal_id: uuid.UUID
    name: str
    event_id: uuid.UUID | None
    idempotency_key: str | None
