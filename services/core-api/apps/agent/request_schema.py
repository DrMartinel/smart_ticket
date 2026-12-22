"""Request bodies for the agent's routes (F15 §h.2)."""

from __future__ import annotations

import uuid
from typing import Literal

from ninja import Schema
from pydantic import ConfigDict, Field, field_validator, model_validator

from apps.agent.models import AgentSurface
from apps.tickets.request_schema import TicketBody, TicketIn, TicketSubject

PageEntityKind = Literal[
    "ticket",
    "review_item",
    "incident",
    "kb_draft",
    "kb_entity",
    "server",
    "volume",
    "network",
    "security_group",
    "team",
    "security_alert",
]


def _check_kv(
    mapping: dict[str, str],
    *,
    field_name: str,
    max_entries: int,
    max_key_len: int,
    max_val_len: int,
) -> dict[str, str]:
    if len(mapping) > max_entries:
        raise ValueError(f"{field_name} has at most {max_entries} entries")
    cleaned: dict[str, str] = {}
    for raw_k, raw_v in mapping.items():
        k = raw_k.strip()
        v = raw_v.strip()
        if not k or len(k) > max_key_len:
            raise ValueError(f"{field_name} keys must be 1..{max_key_len} characters")
        if len(v) > max_val_len:
            raise ValueError(f"{field_name} values must be at most {max_val_len} characters")
        cleaned[k] = v
    return cleaned


class AgentPageContextIn(Schema):
    """Structured context of the console page the person is viewing."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    path: str = Field(min_length=1, max_length=256)
    page_label: str = Field(default="", max_length=100)
    entity_kind: PageEntityKind | None = None
    entity_id: str | None = Field(default=None, max_length=128)
    query: dict[str, str] = Field(default_factory=dict)
    visible_ids: list[str] = Field(default_factory=list)
    summary: dict[str, str] = Field(default_factory=dict)

    @field_validator("path")
    @classmethod
    def _path_starts_with_slash(cls, v: str) -> str:
        if not v.startswith("/"):
            raise ValueError("path must start with '/'")
        return v

    @field_validator("query")
    @classmethod
    def _validate_query(cls, v: dict[str, str]) -> dict[str, str]:
        return _check_kv(v, field_name="query", max_entries=12, max_key_len=40, max_val_len=120)

    @field_validator("visible_ids")
    @classmethod
    def _validate_visible_ids(cls, v: list[str]) -> list[str]:
        if len(v) > 20:
            raise ValueError("visible_ids has at most 20 items")
        cleaned: list[str] = []
        for item in v:
            s = item.strip()
            if not s or len(s) > 64:
                raise ValueError("visible_ids items must be 1..64 characters")
            cleaned.append(s)
        return cleaned

    @field_validator("summary")
    @classmethod
    def _validate_summary(cls, v: dict[str, str]) -> dict[str, str]:
        return _check_kv(v, field_name="summary", max_entries=12, max_key_len=40, max_val_len=160)


class AgentTurnIn(Schema):
    """One message to the agent."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    message: str = Field(min_length=1, max_length=4_000)
    surface: AgentSurface
    # The conversation the message continues; none starts a new one.
    conversation_id: uuid.UUID | None = None
    page_context: AgentPageContextIn | None = None


class AgentTicketIn(Schema):
    """The subject and body the person sends with a turn's ticket, or neither for the ticket as
    offered (ADR-0059)."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    subject: TicketSubject | None = None
    body: TicketBody | None = None
    # The servers the person ticked for support to start (F23 BR-F23-15).
    support_may_start: list[str] = []

    @model_validator(mode="after")
    def both_or_neither(self) -> AgentTicketIn:
        if (self.subject is None) != (self.body is None):
            raise ValueError("send both a subject and a body, or neither")
        return self

    def ticket_in(self) -> TicketIn | None:
        """The ticket as the person sent it; none for the ticket as offered."""
        if self.subject is None or self.body is None:
            return None
        return TicketIn(subject=self.subject, body=self.body)


class AgentConversationsDeleteIn(Schema):
    """Conversations to remove in one call."""

    model_config = ConfigDict(extra="forbid")

    conversation_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
