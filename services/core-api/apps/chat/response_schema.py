"""Response shapes for the chat endpoints: one chat ticket and where it stands, as the requester
is allowed to see it."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from ninja import Schema

from apps.incidents.response_schema import IncidentBannerOut


class ChatState(StrEnum):
    # Masked and handed to the pipeline; no decision yet.
    THINKING = "thinking"
    # Decided: the ticket is with support.
    WITH_SUPPORT = "with_support"


class ChatTurnOut(Schema):
    public_id: str
    # Masked, as stored: the raw text never outlives the submit request.
    question_masked: str
    state: ChatState
    created_at: datetime
    # Where support has the ticket, in the workflow's words ("In progress").
    status_name: str | None = None
    resolved: bool = False
    # The chat conversation the question belongs to (F3).
    conversation_id: uuid.UUID | None = None
    # The confirmed incident the ticket is linked to (F7 FR-F7-012).
    incident: IncidentBannerOut | None = None
