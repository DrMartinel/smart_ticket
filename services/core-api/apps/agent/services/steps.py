"""Live recording of an agent turn's tool calls as the route gate counts them, and completing
those rows from ai-engine's final response without creating duplicates."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import IntegrityError, models, transaction
from django.http import HttpRequest
from django.utils import timezone
from ninja import Status

from apps.agent.domain.trace import extract_observation, extract_resource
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
from apps.infra.models import InfraQuery
from infrastructure.dtos import AgentStep as AgentStepDto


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

    def begin(self, origin: AgentOrigin, request: HttpRequest) -> LiveStep:
        """Creates a `running` step row for `origin`'s call; uses `origin.step` as `seq` when
        available so ai-engine's final step completes the same row."""
        now = timezone.now()
        method = (request.method or "")[:METHOD_MAX_LENGTH]
        path = request.path[:PATH_MAX_LENGTH]
        tool = origin.tool[:TOOL_MAX_LENGTH]
        resource = extract_resource(tool, path)
        row = self._create_row(
            turn_id=origin.turn,
            preferred_seq=origin.step,
            tool=tool,
            method=method,
            path=path,
            status_code=None,
            outcome=AgentStepOutcome.RUNNING,
            started_at=now,
            resource=resource,
        )
        return LiveStep(
            step_id=row.id,
            turn_id=origin.turn,
            tool=tool,
            path=path,
            started_at=now,
            started_mono=time.monotonic(),
        )

    def finish(self, live: LiveStep, result: Any) -> None:
        """Completes a live step after its route handler returns normally."""
        status_code = 200
        value = result
        if isinstance(result, Status):
            status_code = result.status_code
            value = result.value
        rows, finding = extract_observation(live.tool, value)
        resource = extract_resource(live.tool, live.path, value)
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

    def finish_action(
        self,
        live: LiveStep,
        action: AgentAction,
        *,
        outcome: AgentStepOutcome,
        status_code: int,
    ) -> None:
        """Completes a live step that proposed a confirmation or draft action."""
        duration_ms = max(0, int((time.monotonic() - live.started_mono) * 1000))
        update: dict[str, Any] = {
            "status_code": status_code,
            "outcome": outcome.value,
            "duration_ms": duration_ms,
            "action_id": action.id,
        }
        if action.target_ref and "/" not in action.target_ref:
            update["resource"] = action.target_ref[:120]
        AgentStep.objects.filter(id=live.step_id).update(**update)

    def fail(
        self,
        live: LiveStep,
        *,
        status_code: int | None,
        outcome: AgentStepOutcome,
    ) -> None:
        """Completes a live step whose route handler raised a refusal or failure."""
        duration_ms = max(0, int((time.monotonic() - live.started_mono) * 1000))
        infra_query_id = self._find_infra_query(live, None)
        AgentStep.objects.filter(id=live.step_id).update(
            status_code=status_code,
            outcome=outcome.value,
            duration_ms=duration_ms,
            infra_query_id=infra_query_id,
        )

    def record_refused(
        self,
        origin: AgentOrigin,
        request: HttpRequest,
        status_code: int,
    ) -> AgentStep | None:
        """Records a call refused at the gate (permission, tier, or step/tool cap)."""
        if not AgentTurn.objects.filter(id=origin.turn).exists():
            return None
        now = timezone.now()
        method = (request.method or "")[:METHOD_MAX_LENGTH]
        path = request.path[:PATH_MAX_LENGTH]
        tool = origin.tool[:TOOL_MAX_LENGTH]
        return self._create_row(
            turn_id=origin.turn,
            preferred_seq=origin.step,
            tool=tool,
            method=method,
            path=path,
            status_code=status_code,
            outcome=AgentStepOutcome.REFUSED,
            started_at=now,
            duration_ms=0,
            resource=extract_resource(tool, path),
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
        *,
        turn_id: uuid.UUID,
        preferred_seq: int | None,
        tool: str,
        method: str,
        path: str,
        status_code: int | None,
        outcome: AgentStepOutcome,
        started_at: datetime,
        duration_ms: int | None = None,
        resource: str = "",
    ) -> AgentStep:
        seq = preferred_seq
        if seq is not None:
            try:
                with transaction.atomic():
                    return AgentStep.objects.create(
                        turn_id=turn_id,
                        seq=seq,
                        tool=tool,
                        arguments_masked={},
                        method=method,
                        path=path,
                        status_code=status_code,
                        outcome=outcome.value,
                        started_at=started_at,
                        duration_ms=duration_ms,
                        resource=resource,
                    )
            except IntegrityError:
                pass
        last = AgentStep.objects.filter(turn_id=turn_id).aggregate(last=models.Max("seq"))["last"]
        return AgentStep.objects.create(
            turn_id=turn_id,
            seq=(last or 0) + 1,
            tool=tool,
            arguments_masked={},
            method=method,
            path=path,
            status_code=status_code,
            outcome=outcome.value,
            started_at=started_at,
            duration_ms=duration_ms,
            resource=resource,
        )

    def _find_infra_query(self, live: LiveStep, value: Any) -> uuid.UUID | None:
        query_id = getattr(value, "query_id", None) if value is not None else None
        if isinstance(query_id, str):
            try:
                parsed = uuid.UUID(query_id)
                if InfraQuery.objects.filter(id=parsed, agent_turn_id=live.turn_id).exists():
                    return parsed
            except ValueError:
                pass
        return (
            InfraQuery.objects.filter(
                agent_turn_id=live.turn_id,
                created_at__gte=live.started_at,
            )
            .order_by("-created_at")
            .values_list("id", flat=True)
            .first()
        )


agent_steps = AgentSteps()
