"""
A tool: one core-api route the agent may call, the arguments the model
gives it, and the projection of its answer the model sees (spec F15 §h.1).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from string import Formatter
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ai_engine.agent.tools import client
from ai_engine.agent.tools.client import Reply
from ai_engine.graph.agent_state import AgentChoice


class Tier(StrEnum):
    """The route's agent tier in core-api (ADR-0046 §5)."""

    READ = "read"
    SELF = "self"
    CONFIRM = "confirm"
    HUMAN_ONLY = "human_only"


class ToolInput(BaseModel):
    """A tool's arguments. Unknown keys are refused."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class UnknownPersonHandleError(ValueError):
    """A tool call named a person handle that this turn never issued (BR-F16-04)."""


class PublicIdIn(ToolInput):
    """A tool's arguments naming one ticket by its public id."""

    public_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$")


@dataclass(frozen=True)
class Context:
    """Who the turn acts for, the step a call belongs to, and the items its results offered by
    ref, as code needs them; none of it reaches the model."""

    token: SecretStr
    actor_id: UUID | None
    actor_username: str
    chat_conversation_id: UUID | None
    step: int | None = None
    refs: dict[str, AgentChoice] = field(default_factory=dict)
    handles: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Tool:
    """One core-api route the agent may call, at its tier."""

    name: str
    surface: Literal["chat", "console"]
    tier: Tier
    method: str
    path: str
    Input: type[ToolInput]
    description: str
    project: Callable[[Any, Context], Any]
    query: tuple[str, ...] = ()
    fixed: Mapping[str, Any] = field(default_factory=dict)
    person_args: tuple[str, ...] = ()

    @property
    def writes(self) -> bool:
        """Whether the route changes anything."""
        return self.tier is not Tier.READ

    def path_for(self, values: Mapping[str, Any]) -> str:
        """The route's path with `values` filled in."""
        names = [name for _, name, _, _ in Formatter().parse(self.path) if name]
        parts = {name: quote(str(values[name]), safe="") for name in names}
        if any(part in {".", ".."} for part in parts.values()):
            raise ValueError("a path segment may not be . or ..")
        return self.path.format(**parts)

    def run(self, args: ToolInput, context: Context) -> tuple[str, Reply]:
        """Calls the route once; the path sent and core-api's reply."""
        values = args.model_dump(mode="json", exclude_none=True, by_alias=True)
        for key in self.person_args:
            if (given := values.get(key)) is not None:
                if given == "you":
                    if not context.actor_username:
                        raise UnknownPersonHandleError(str(given))
                    values[key] = context.actor_username
                elif isinstance(given, str) and given in context.handles:
                    values[key] = context.handles[given]
                else:
                    raise UnknownPersonHandleError(str(given))
        path = self.path_for(values)
        in_path = {name for _, name, _, _ in Formatter().parse(self.path) if name}
        params = {k: v for k, v in values.items() if k in self.query}
        body = {k: v for k, v in values.items() if k not in in_path and k not in self.query}
        json = None if self.method == "GET" else {**body, **self.fixed}
        reply = client.core_api.send(
            self.method,
            path,
            context.token,
            self.name,
            read=not self.writes,
            step=context.step,
            params=params or None,
            json=json,
        )
        return path, reply

    def describe(self) -> dict[str, Any]:
        """The tool as the prompt lists it."""
        return {
            "name": self.name,
            "description": self.description,
            "arguments": self.Input.model_json_schema(),
        }
