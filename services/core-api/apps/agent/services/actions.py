"""Calls an agent made on `confirm` and `human_only` routes: storing them, and applying one when a
person sends it with their own session (F15, ADR-0046 §7–8)."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from pydantic_core import to_jsonable_python

from apps.accounts.models import User
from apps.accounts.services.sessions import AGENT_ACT
from apps.agent.models import (
    PATH_MAX_LENGTH,
    AgentAction,
    AgentActionKind,
    AgentActionState,
    AgentTargetKind,
    AgentTurn,
)
from apps.audit.context import audit_context
from apps.audit.models import AuditLog
from apps.core.errors import CodedError, OutcomeUnknownError
from apps.review.models import ReviewItem
from apps.tickets.models import Ticket

# The header a client sends with a call to apply the agent action it names.
AGENT_ACTION_HEADER = "X-Agent-Action"


class AgentActionRefusal(StrEnum):
    MISMATCH = "agent_action_mismatch"
    NOT_PENDING = "agent_action_not_pending"
    EXPIRED = "agent_action_expired"
    PATH_TOO_LONG = "agent_action_path_too_long"
    # A confirm on a target that already has one waiting in the conversation (ADR-0054 R3).
    PENDING = "agent_action_pending"
    ACTION_LIMIT = "agent_action_limit"
    CONFLICTS = "agent_action_conflicts"


def _expected_version(arguments: dict[str, Any]) -> int | None:
    """The `expected_version` in `arguments`, at top level or in `payload`."""
    if arguments.get("expected_version") is not None:
        return arguments["expected_version"]
    payload = arguments.get("payload")
    return payload.get("expected_version") if isinstance(payload, dict) else None


def sync_pending_actions(turn_id: uuid.UUID) -> None:
    """Updates `AgentTurn.pending_actions` to the remaining pending confirm count."""
    remaining = AgentAction.objects.filter(
        turn_id=turn_id,
        kind=AgentActionKind.CONFIRM.value,
        state=AgentActionState.PENDING.value,
    ).count()
    AgentTurn.objects.filter(id=turn_id).update(pending_actions=remaining)


class AgentActionError(CodedError):
    """An apply core-api refuses."""

    code: AgentActionRefusal

    @classmethod
    def not_pending(cls) -> AgentActionError:
        return cls(409, AgentActionRefusal.NOT_PENDING, "no pending action of yours has this id")


class AgentActionPending(Exception):
    """An agent's call on a `confirm` route, stored and waiting for the user; answered 202."""

    def __init__(self, action: AgentAction) -> None:
        super().__init__(str(action.id))
        self.action = action


@dataclass(frozen=True)
class AgentCall:
    """One call to a route: its method, route pattern, concrete path, validated arguments, and
    the value of the route's one path parameter ("" when it has none or several)."""

    method: str
    route: str
    path: str
    arguments: dict[str, Any]
    path_value: str = ""

    @classmethod
    def of(cls, request: HttpRequest, kwargs: dict[str, Any]) -> AgentCall:
        match = getattr(request, "resolver_match", None)
        arguments = {
            name: to_jsonable_python(value)
            for name, value in kwargs.items()
            if not isinstance(value, HttpResponse)
        }
        in_path = list(match.kwargs) if match is not None else []
        return cls(
            method=request.method or "",
            route=match.route if match is not None else request.path,
            path=request.path,
            arguments=arguments,
            path_value=str(arguments[in_path[0]]) if len(in_path) == 1 else "",
        )

    def sha256(self) -> str:
        canonical = json.dumps(
            {
                "method": self.method,
                "route": self.route,
                "path": self.path,
                "arguments": self.arguments,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class AgentOrigin:
    """The agent turn a call came from, the tool that made it, the step of the turn it
    belongs to (None when the call names none), and the turn's surface."""

    conversation: uuid.UUID
    turn: uuid.UUID
    tool: str
    step: int | None = None
    surface: str | None = None

    def audit_fields(self) -> dict[str, str]:
        return {
            "via": AGENT_ACT,
            "agent_conversation_id": str(self.conversation),
            "agent_turn_id": str(self.turn),
            "agent_tool": self.tool,
        }


_applying: ContextVar[AgentAction | None] = ContextVar("agent_action_applying", default=None)


class AgentActions:
    """Stores the calls an agent may not make itself and applies them for a person."""

    def propose(
        self,
        kind: AgentActionKind,
        user: User,
        call: AgentCall,
        origin: AgentOrigin,
        target: AgentTargetKind | None,
        *,
        raised_from: str | None = None,
        guard_name: str | None = None,
    ) -> AgentAction:
        """Stores `call` as a pending confirm or draft on the route's `target`, named by the
        route's path parameter, and audits it."""
        th = settings.THRESHOLDS.agent
        lifetime = (
            timedelta(minutes=th.confirm_ttl_minutes)
            if kind is AgentActionKind.CONFIRM
            else timedelta(hours=th.draft_ttl_hours)
        )
        if len(call.path) > PATH_MAX_LENGTH:
            self.refuse(user, call, origin, AgentActionRefusal.PATH_TOO_LONG)
            raise AgentActionError(
                422, AgentActionRefusal.PATH_TOO_LONG, "this call's path is too long to hold"
            )
        if kind is AgentActionKind.CONFIRM and target is not None and self.waiting(call, origin):
            self.refuse(user, call, origin, AgentActionRefusal.PENDING)
            raise AgentActionError(
                409,
                AgentActionRefusal.PENDING,
                "a change on this item is already waiting for the person to confirm",
            )
        with transaction.atomic():
            group_seq = 1
            if kind is AgentActionKind.CONFIRM:
                existing = AgentAction.objects.filter(
                    turn_id=origin.turn,
                    kind=AgentActionKind.CONFIRM.value,
                    state=AgentActionState.PENDING.value,
                )
                existing_count = existing.count()
                if existing_count >= th.max_actions_per_turn:
                    self.refuse(user, call, origin, AgentActionRefusal.ACTION_LIMIT)
                    raise AgentActionError(
                        429,
                        AgentActionRefusal.ACTION_LIMIT,
                        "this turn has proposed all the changes it can",
                    )
                if target is not None and _expected_version(call.arguments) is not None:
                    same_target = existing.filter(
                        target_kind=target.value,
                        target_ref=call.path_value[:64],
                    )
                    if any(_expected_version(row.arguments) is not None for row in same_target):
                        self.refuse(user, call, origin, AgentActionRefusal.CONFLICTS)
                        raise AgentActionError(
                            409,
                            AgentActionRefusal.CONFLICTS,
                            "another versioned change on this item is already waiting in this turn",
                        )
                group_seq = existing_count + 1
            action = AgentAction.objects.create(
                kind=kind.value,
                user=user,
                conversation_id=origin.conversation,
                turn_id=origin.turn,
                tool=origin.tool,
                method=call.method,
                route=call.route,
                path=call.path,
                arguments=call.arguments,
                arguments_sha256=call.sha256(),
                target_kind=target.value if target is not None else "",
                target_ref=call.path_value[:64] if target is not None else "",
                group_seq=group_seq,
                expires_at=timezone.now() + lifetime,
            )
            if kind is AgentActionKind.CONFIRM:
                AgentTurn.objects.filter(id=origin.turn).update(pending_actions=group_seq)
            audit_payload: dict[str, Any] = {
                "route": call.route,
                "method": call.method,
                "agent_action_id": str(action.id),
                **origin.audit_fields(),
            }
            if kind is AgentActionKind.DRAFT:
                if raised_from is not None:
                    audit_payload["raised_from"] = raised_from
                if guard_name:
                    audit_payload["guard"] = guard_name
            AuditLog.objects.record(
                "agent_action_proposed"
                if kind is AgentActionKind.CONFIRM
                else "agent_draft_created",
                actor_type="human",
                actor_id=user.id,
                payload=audit_payload,
            )
        return action

    def waiting(self, call: AgentCall, origin: AgentOrigin) -> bool:
        """Whether the conversation already holds a pending, unexpired confirm on the route and
        target `call` names (ADR-0054 R3)."""
        return AgentAction.objects.filter(
            conversation_id=origin.conversation,
            kind=AgentActionKind.CONFIRM.value,
            route=call.route,
            target_ref=call.path_value[:64],
            state=AgentActionState.PENDING.value,
            expires_at__gt=timezone.now(),
        ).exists()

    def refuse(
        self, user: User, call: AgentCall, origin: AgentOrigin, reason: AgentActionRefusal
    ) -> None:
        """Audits an agent call the action store refused."""
        AuditLog.objects.record(
            "agent_call_refused",
            actor_type="human",
            actor_id=user.id,
            payload={
                "route": call.route,
                "method": call.method,
                "reason": reason.value,
                **origin.audit_fields(),
            },
        )

    @contextmanager
    def applying(self, action_id: str, user: User, call: AgentCall) -> Iterator[AgentAction]:
        """Runs the block as `user` applying their pending action `action_id`: the action is
        claimed first, put back to pending if the block raises, ended `outcome_unknown` if it
        raises `OutcomeUnknownError`, and audited as applied after the block succeeds."""
        try:
            key = uuid.UUID(action_id)
        except ValueError as e:
            raise AgentActionError.not_pending() from e
        now = timezone.now()
        if AgentAction.objects.filter(
            id=key, user=user, state=AgentActionState.PENDING.value, expires_at__lte=now
        ).update(state=AgentActionState.EXPIRED.value, resolved_at=now):
            raise AgentActionError(410, AgentActionRefusal.EXPIRED, "this action has expired")
        with transaction.atomic():
            action = (
                AgentAction.objects.select_for_update()
                .filter(id=key, user=user, state=AgentActionState.PENDING.value, expires_at__gt=now)
                .first()
            )
            if action is None:
                raise AgentActionError.not_pending()
            confirm = action.kind == AgentActionKind.CONFIRM.value
            same_call = (
                action.arguments_sha256 == call.sha256() if confirm else action.path == call.path
            )
            if (action.method, action.route) != (call.method, call.route) or not same_call:
                raise AgentActionError(
                    409,
                    AgentActionRefusal.MISMATCH,
                    "this call is not the one the assistant proposed",
                )
            action.state = AgentActionState.APPLIED.value
            action.resolved_at = timezone.now()
            action.resolved_by = user
            action.save(update_fields=["state", "resolved_at", "resolved_by"])
            if confirm:
                sync_pending_actions(action.turn_id)
        origin = AgentOrigin(action.conversation_id, action.turn_id, action.tool)
        fields = (
            {
                **origin.audit_fields(),
                "agent_action_id": str(action.id),
                "confirmed_by": str(user.id),
            }
            if confirm
            else {"agent_draft_id": str(action.id)}
        )
        token = _applying.set(action)
        try:
            with audit_context(fields):
                try:
                    yield action
                except OutcomeUnknownError:
                    AgentAction.objects.filter(
                        id=action.id, state=AgentActionState.APPLIED.value
                    ).update(state=AgentActionState.OUTCOME_UNKNOWN.value)
                    AuditLog.objects.record(
                        "agent_action_outcome_unknown",
                        actor_type="human",
                        actor_id=user.id,
                        payload={
                            "route": action.route,
                            "method": action.method,
                            "kind": action.kind,
                        },
                    )
                    raise
                except BaseException:
                    AgentAction.objects.filter(
                        id=action.id, state=AgentActionState.APPLIED.value
                    ).update(
                        state=AgentActionState.PENDING.value, resolved_at=None, resolved_by=None
                    )
                    if confirm:
                        sync_pending_actions(action.turn_id)
                    raise
                AuditLog.objects.record(
                    "agent_action_applied",
                    actor_type="human",
                    actor_id=user.id,
                    payload={"route": action.route, "method": action.method, "kind": action.kind},
                )
        finally:
            _applying.reset(token)

    def supersede_stale(self, now: datetime) -> int:
        """Ends the pending actions whose review was decided or whose ticket moved past the version
        they were proposed on, and returns how many."""
        pending = AgentAction.objects.filter(state=AgentActionState.PENDING.value)
        reviews = {
            str(action.id): action.target_ref
            for action in pending.filter(
                target_kind=AgentTargetKind.REVIEW_ITEM.value, path__startswith="/api/review/items/"
            )
        }
        decided = {
            str(pk)
            for pk in ReviewItem.objects.filter(id__in=reviews.values())
            .exclude(state__in=ReviewItem.OPEN_STATES)
            .values_list("id", flat=True)
        }
        stale = {pk for pk, item in reviews.items() if item in decided}
        on_tickets = [
            (str(action.id), action.target_ref, version)
            for action in pending.filter(target_kind=AgentTargetKind.TICKET.value)
            if (version := _expected_version(action.arguments)) is not None
        ]
        versions = dict(
            Ticket.objects.filter(public_id__in=[ref for _, ref, _ in on_tickets]).values_list(
                "public_id", "version"
            )
        )
        stale |= {pk for pk, ref, version in on_tickets if versions.get(ref, version) != version}
        rows = pending.filter(id__in=stale)
        turn_ids = list(rows.values_list("turn_id", flat=True).distinct())
        ended = rows.update(state=AgentActionState.SUPERSEDED.value, resolved_at=now)
        for turn_id in turn_ids:
            sync_pending_actions(turn_id)
        return ended

    def draft_being_applied(self) -> uuid.UUID | None:
        """The agent draft the current request is applying, if any."""
        action = _applying.get()
        if action is None or action.kind != AgentActionKind.DRAFT.value:
            return None
        return action.id


# --- the agent actions service ---

agent_actions = AgentActions()
