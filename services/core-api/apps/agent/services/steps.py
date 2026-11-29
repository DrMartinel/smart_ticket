"""Live recording of an agent turn's tool calls as the route gate counts them, and completing
those rows from ai-engine's final response without creating duplicates."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import IntegrityError, models, transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from ninja import Status
from ninja.errors import HttpError

from apps.agent.domain.trace import extract_observation, extract_resource, plain_resource
from apps.agent.models import (
    METHOD_MAX_LENGTH,
    PATH_MAX_LENGTH,
    TOOL_MAX_LENGTH,
    AgentAction,
    AgentStep,
    AgentStepOutcome,
    AgentTurn,
)
from apps.agent.services.actions import AgentOrigin
from apps.core.errors import CodedError, OutcomeUnknownError
from apps.infra.models import InfraQuery
from infrastructure.dtos import AgentStep as AgentStepDto

logger = logging.getLogger(__name__)

_INFRA_PATH_PREFIXES = ("/api/infra/", "/api/requester/infra/")
_SEQ_INSERT_ATTEMPTS = 3


@dataclass(frozen=True)
class LiveStep:
    """Handle for an `agent_steps` row written when the gate admits an agent's tool call."""

    step_id: uuid.UUID
    turn_id: uuid.UUID
    tool: str
    path: str
    started_at: datetime
    started_mono: float


class AgentSteps:
    """Writes live `agent_steps` rows on the route gate and completes them when the turn ends."""

    def begin(self, origin: AgentOrigin, request: HttpRequest) -> LiveStep | None:
        """Creates a `running` step row for `origin`'s call using `origin.step` as `seq` when
        available; best-effort so trace recording never fails the route call."""
        try:
            row = self._create_row(origin, request, outcome=AgentStepOutcome.RUNNING)
        except Exception:  # noqa: BLE001
            logger.warning("agent trace: failed to record live step start", exc_info=True)
            return None
        return LiveStep(
            step_id=row.id,
            turn_id=origin.turn,
            tool=row.tool,
            path=row.path,
            started_at=row.started_at,
            started_mono=time.monotonic(),
        )

    def finish(self, live: LiveStep | None, result: Any) -> None:
        """Completes a live step after its route handler returns normally."""
        if live is None:
            return
        try:
            status_code = 200
            value = result
            if isinstance(result, Status):
                status_code = result.status_code
                value = result.value
            obs_value = list(value) if isinstance(value, QuerySet) else value
            rows, finding = extract_observation(live.tool, obs_value)
            resource = extract_resource(live.tool, live.path, obs_value)
            duration_ms = max(0, int((time.monotonic() - live.started_mono) * 1000))
            infra_query_id = self._find_infra_query(live, value)
            update: dict[str, Any] = {
                "status_code": status_code,
                "outcome": AgentStepOutcome.OK.value,
                "duration_ms": duration_ms,
                "rows": rows,
                "finding": finding,
                "infra_query_id": infra_query_id,
            }
            if resource:
                update["resource"] = resource
            AgentStep.objects.filter(id=live.step_id).update(**update)
        except Exception:  # noqa: BLE001
            logger.warning("agent trace: failed to record live step finish", exc_info=True)

    def finish_action(
        self,
        live: LiveStep | None,
        action: AgentAction,
        *,
        outcome: AgentStepOutcome,
        status_code: int,
    ) -> None:
        """Completes a live step that proposed a confirmation or draft action."""
        if live is None:
            return
        try:
            duration_ms = max(0, int((time.monotonic() - live.started_mono) * 1000))
            update: dict[str, Any] = {
                "status_code": status_code,
                "outcome": outcome.value,
                "duration_ms": duration_ms,
                "action_id": action.id,
            }
            resource = plain_resource(action.target_ref)
            if resource:
                update["resource"] = resource
            AgentStep.objects.filter(id=live.step_id).update(**update)
        except Exception:  # noqa: BLE001
            logger.warning("agent trace: failed to record live action step", exc_info=True)

    def fail(
        self,
        live: LiveStep | None,
        *,
        status_code: int | None,
        outcome: AgentStepOutcome,
    ) -> None:
        """Completes a live step whose route handler raised a refusal or failure."""
        if live is None:
            return
        try:
            duration_ms = max(0, int((time.monotonic() - live.started_mono) * 1000))
            infra_query_id = self._find_infra_query(live, None)
            AgentStep.objects.filter(id=live.step_id).update(
                status_code=status_code,
                outcome=outcome.value,
                duration_ms=duration_ms,
                infra_query_id=infra_query_id,
            )
        except Exception:  # noqa: BLE001
            logger.warning("agent trace: failed to record live step failure", exc_info=True)

    def fail_for_error(self, live: LiveStep | None, exc: BaseException) -> None:
        """Classifies `exc` into a status code and `AgentStepOutcome` and records it on `live`."""
        if isinstance(exc, OutcomeUnknownError):
            self.fail(live, status_code=exc.status, outcome=AgentStepOutcome.UNKNOWN)
        elif isinstance(exc, CodedError):
            outcome = (
                AgentStepOutcome.REFUSED if 400 <= exc.status < 500 else AgentStepOutcome.FAILED
            )
            self.fail(live, status_code=exc.status, outcome=outcome)
        elif isinstance(exc, HttpError):
            outcome = (
                AgentStepOutcome.REFUSED
                if 400 <= exc.status_code < 500
                else AgentStepOutcome.FAILED
            )
            self.fail(live, status_code=exc.status_code, outcome=outcome)
        else:
            self.fail(live, status_code=None, outcome=AgentStepOutcome.FAILED)

    def record_refused(
        self,
        origin: AgentOrigin,
        request: HttpRequest,
        status_code: int,
    ) -> AgentStep | None:
        """Records a call refused at the gate (permission, tier, or step/tool cap)."""
        try:
            if not AgentTurn.objects.filter(id=origin.turn).exists():
                return None
            return self._create_row(
                origin,
                request,
                outcome=AgentStepOutcome.REFUSED,
                status_code=status_code,
                duration_ms=0,
            )
        except Exception:  # noqa: BLE001
            logger.warning("agent trace: failed to record refused step", exc_info=True)
            return None

    def abandon(self, turn_id: uuid.UUID) -> None:
        """Marks any still-`running` steps on `turn_id` as `unknown` when a turn hands off
        without completing through `_record`."""
        AgentStep.objects.filter(turn_id=turn_id, outcome=AgentStepOutcome.RUNNING.value).update(
            outcome=AgentStepOutcome.UNKNOWN.value
        )

    def complete(
        self,
        turn: AgentTurn,
        steps: list[AgentStepDto],
        actions: set[uuid.UUID],
    ) -> None:
        """Merges ai-engine's final step records into the turn's live `agent_steps` rows without
        creating duplicates, clearing `finding` and `resource` on any injection-flagged step."""
        existing = {s.seq: s for s in AgentStep.objects.filter(turn=turn)}
        to_create: list[AgentStep] = []
        to_update: list[AgentStep] = []
        for step in steps:
            action_id = step.action_id if step.action_id in actions else None
            tool = step.tool[:TOOL_MAX_LENGTH]
            method = step.method[:METHOD_MAX_LENGTH]
            path = step.path[:PATH_MAX_LENGTH]
            row = existing.get(step.seq)
            if row is not None:
                row.tool = tool
                row.arguments_masked = step.arguments
                row.method = method
                row.path = path
                if step.status_code is not None:
                    row.status_code = step.status_code
                row.outcome = step.outcome
                row.injection_flagged = step.injection_flagged
                if action_id is not None:
                    row.action_id = action_id
                if step.injection_flagged:
                    row.finding = ""
                    row.resource = ""
                elif not row.resource:
                    row.resource = extract_resource(tool, path)
                to_update.append(row)
            else:
                to_create.append(
                    AgentStep(
                        turn=turn,
                        seq=step.seq,
                        tool=tool,
                        arguments_masked=step.arguments,
                        method=method,
                        path=path,
                        status_code=step.status_code,
                        outcome=step.outcome,
                        injection_flagged=step.injection_flagged,
                        resource="" if step.injection_flagged else extract_resource(tool, path),
                        action_id=action_id,
                    )
                )
        if to_update:
            AgentStep.objects.bulk_update(
                to_update,
                [
                    "tool",
                    "arguments_masked",
                    "method",
                    "path",
                    "status_code",
                    "outcome",
                    "injection_flagged",
                    "finding",
                    "resource",
                    "action_id",
                ],
            )
        if to_create:
            AgentStep.objects.bulk_create(to_create)

    def _create_row(
        self,
        origin: AgentOrigin,
        request: HttpRequest,
        *,
        outcome: AgentStepOutcome,
        status_code: int | None = None,
        duration_ms: int | None = None,
    ) -> AgentStep:
        now = timezone.now()
        method = (request.method or "")[:METHOD_MAX_LENGTH]
        path = request.path[:PATH_MAX_LENGTH]
        tool = origin.tool[:TOOL_MAX_LENGTH]
        resource = extract_resource(tool, path)
        fields: dict[str, Any] = {
            "turn_id": origin.turn,
            "tool": tool,
            "arguments_masked": {},
            "method": method,
            "path": path,
            "status_code": status_code,
            "outcome": outcome.value,
            "started_at": now,
            "duration_ms": duration_ms,
            "resource": resource,
        }
        if origin.step is not None:
            try:
                with transaction.atomic():
                    return AgentStep.objects.create(seq=origin.step, **fields)
            except IntegrityError:
                pass
        last_error: IntegrityError | None = None
        for _ in range(_SEQ_INSERT_ATTEMPTS):
            last = AgentStep.objects.filter(turn_id=origin.turn).aggregate(last=models.Max("seq"))[
                "last"
            ]
            try:
                with transaction.atomic():
                    return AgentStep.objects.create(seq=(last or 0) + 1, **fields)
            except IntegrityError as exc:
                last_error = exc
        assert last_error is not None
        raise last_error

    def _find_infra_query(self, live: LiveStep, value: Any) -> uuid.UUID | None:
        if not live.path.startswith(_INFRA_PATH_PREFIXES):
            return None
        query_id = getattr(value, "query_id", None) if value is not None else None
        if isinstance(query_id, str):
            try:
                parsed = uuid.UUID(query_id)
                if InfraQuery.objects.filter(id=parsed, agent_turn_id=live.turn_id).exists():
                    return parsed
            except ValueError:
                pass
        already_linked = AgentStep.objects.filter(
            turn_id=live.turn_id, infra_query_id__isnull=False
        ).values("infra_query_id")
        return (
            InfraQuery.objects.filter(
                agent_turn_id=live.turn_id,
                created_at__gte=live.started_at,
            )
            .exclude(id__in=already_linked)
            .order_by("-created_at")
            .values_list("id", flat=True)
            .first()
        )


# ── singleton ──

agent_steps = AgentSteps()
