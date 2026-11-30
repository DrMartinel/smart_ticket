"""An automation's requests: its token checked, and each write admitted only while the
automation flag is live, under its rate, short of max_hops, on a ticket security doesn't hold
and with an unused idempotency key; every write is recorded (F18 BR-F18-05..11)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.audit.context import audit_context
from apps.audit.models import AuditLog
from apps.automation.domain.errors import AutomationError
from apps.automation.domain.origin import AutomationOrigin
from apps.automation.domain.vocabulary import (
    EVENT_HEADER,
    IDEMPOTENCY_HEADER,
    AutomationRefusal,
)
from apps.automation.models import AutomationToken, AutomationWrite
from apps.automation.services.principals import token_hash
from apps.core.errors import CodedError

if TYPE_CHECKING:
    from apps.accounts.permissions import Caller

_KEY_MAX = 100


class AutomationGate:
    """Authenticates automation tokens and admits or refuses their writes."""

    def authenticate(self, request: HttpRequest, secret: str) -> Caller | None:
        """The caller a usable token belongs to, or None."""
        from apps.accounts.permissions import Caller

        token = (
            AutomationToken.objects.usable()
            .select_related("principal", "principal__user")
            .filter(token_hash=token_hash(secret))
            .first()
        )
        if token is None or not token.principal.user.is_active:
            return None
        AutomationToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
        principal = token.principal
        request.user = principal.user
        key = request.headers.get(IDEMPOTENCY_HEADER, "").strip()[:_KEY_MAX] or None
        match = getattr(request, "resolver_match", None)
        return Caller(
            user=principal.user,
            route=match.route if match is not None else request.path,
            method=request.method or "",
            trace_id=getattr(request, "trace_id", None),
            automation=AutomationOrigin(
                principal.id, principal.name, self.event_id_of(request), key
            ),
        )

    def run(
        self,
        caller: Caller,
        request: HttpRequest,
        kwargs: Mapping[str, Any],
        call: Callable[[], Any],
        *,
        writes: bool,
    ) -> Any:
        """Runs an admitted automation call: a read as it is, a write through the gate."""
        origin = caller.automation
        assert origin is not None
        if not writes:
            with audit_context(self.fields(origin, hops=None)):
                return call()
        hops = self.hops_of(origin)
        write = AutomationWrite(
            principal_id=origin.principal_id,
            method=caller.method,
            route=caller.route[:200],
            path=request.path[:300],
            event_id=origin.event_id,
            hops=hops,
            idempotency_key=origin.idempotency_key,
        )
        replay = self.admit(write, origin, kwargs)
        if replay is not None:
            return replay
        try:
            with audit_context(self.fields(origin, hops=hops)):
                result = call()
        except CodedError as e:
            write.status_code, write.refusal = e.status, e.code.value
            write.save()
            raise
        write.status_code = 200
        write.save()
        return result

    def admit(
        self, write: AutomationWrite, origin: AutomationOrigin, kwargs: Mapping[str, Any]
    ) -> JsonResponse | None:
        """Refuses the write, recording why, or answers a replayed key; None admits it."""
        from apps.rollout.domain.vocabulary import FlagBranch
        from apps.rollout.services.rollout import rollout
        from apps.tickets.models import Ticket

        caps = settings.THRESHOLDS.automation
        if not rollout.is_live(FlagBranch.AUTOMATION):
            self.refuse(write, 423, AutomationRefusal.AUTOMATION_OFF, "automation is turned off")
        if (
            AutomationWrite.objects.in_last_minute_count(write.principal_id)
            >= caps.max_writes_per_minute_per_principal
        ):
            self.refuse(
                write, 429, AutomationRefusal.AUTOMATION_RATE_LIMITED, "too many writes a minute"
            )
        if write.hops > caps.max_hops:
            self.refuse(
                write,
                409,
                AutomationRefusal.AUTOMATION_LOOP,
                f"this write is {write.hops} hops from a person; the limit is {caps.max_hops}",
            )
        public_id = kwargs.get("public_id")
        if isinstance(public_id, str):
            ticket = Ticket.objects.filter(public_id=public_id).first()
            if ticket is not None and ticket.is_held_by_security():
                self.refuse(
                    write,
                    423,
                    AutomationRefusal.AUTOMATION_SECURITY_HOLD,
                    "security holds this ticket",
                )
        if origin.idempotency_key:
            first = AutomationWrite.objects.keyed(write.principal_id, origin.idempotency_key)
            if first is not None:
                if (first.method, first.path) != (write.method, write.path):
                    self.refuse(
                        write,
                        409,
                        AutomationRefusal.IDEMPOTENCY_CONFLICT,
                        "this idempotency key was used for another request",
                    )
                return JsonResponse(
                    {
                        "idempotent_replay": True,
                        "write": str(first.id),
                        "status_code": first.status_code,
                        "refusal": first.refusal or None,
                    },
                    status=200,
                )
        return None

    def refuse(
        self, write: AutomationWrite, status: int, code: AutomationRefusal, message: str
    ) -> None:
        write.status_code, write.refusal = status, code.value
        write.save()
        AuditLog.objects.record(
            "automation_write_refused",
            actor_type="automation",
            payload={
                "principal": str(write.principal_id),
                "route": write.route,
                "method": write.method,
                "refusal": code.value,
                "hops": write.hops,
                "event": str(write.event_id) if write.event_id else None,
            },
        )
        raise AutomationError(status, code, message)

    def hops_of(self, origin: AutomationOrigin) -> int:
        """One more than the event the write reacts to, or 1 for a write that names none."""
        from apps.notifications.models import Message

        if origin.event_id is None:
            return 1
        message = (
            Message.objects.filter(event_id=origin.event_id, subscription__isnull=False)
            .only("body")
            .first()
        )
        if message is None or not message.body:
            raise AutomationError(
                422,
                AutomationRefusal.AUTOMATION_UNKNOWN_EVENT,
                f"no event {origin.event_id} was sent to a subscriber",
            )
        return int(json.loads(message.body).get("hops", 0)) + 1

    def event_id_of(self, request: HttpRequest) -> uuid.UUID | None:
        raw = request.headers.get(EVENT_HEADER, "").strip()
        if not raw:
            return None
        try:
            return uuid.UUID(raw)
        except ValueError as e:
            raise AutomationError(
                422, AutomationRefusal.AUTOMATION_UNKNOWN_EVENT, f"{EVENT_HEADER} is not an id"
            ) from e

    def fields(self, origin: AutomationOrigin, *, hops: int | None) -> dict[str, Any]:
        """What every audit row and event inside the call says about the automation."""
        fields: dict[str, Any] = {
            "automation": origin.name,
            "automation_principal": str(origin.principal_id),
        }
        if origin.event_id is not None:
            fields["automation_event"] = str(origin.event_id)
        if hops is not None:
            fields["automation_hops"] = hops
        return fields


automation_gate = AutomationGate()
