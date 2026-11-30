"""What the automation principal routes answer."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ninja import Schema


class AutomationPrincipalOut(Schema):
    id: uuid.UUID
    name: str
    description: str
    state: str
    username: str
    permissions: list[str]
    token_prefix: str | None
    token_last_used_at: datetime | None
    created_at: datetime


class AutomationTokenOut(Schema):
    principal: uuid.UUID
    prefix: str
    secret: str
    issued_at: datetime


class AutomationWriteOut(Schema):
    id: uuid.UUID
    principal: str
    method: str
    route: str
    path: str
    event_id: uuid.UUID | None
    hops: int
    status_code: int | None
    refusal: str
    created_at: datetime

    @staticmethod
    def resolve_principal(obj: Any) -> str:
        return str(obj.principal.name)


class AutomationGrantableOut(Schema):
    permission: str
    label: str


class AutomationIdleTimerOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow: str
    status_key: str
    business_minutes: int
    is_active: bool
    change_reason: str
    updated_at: datetime

    @staticmethod
    def resolve_workflow(obj: Any) -> str:
        return str(obj.workflow.name)
