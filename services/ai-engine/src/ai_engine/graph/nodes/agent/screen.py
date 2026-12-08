"""ScreenMessageNode: the person's masked message, screened before any model call (FR-F15-011)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from ai_engine.graph.agent_state import AgentState, AgentStopReason
from ai_engine.graph.build.node import BaseNode
from ai_engine.graph.nodes.injection_patterns import matches


class ScreenOutcome(StrEnum):
    CLEAR = "Clear"
    INJECTION_DETECTED = "InjectionDetected"


class ScreenMessageNode(BaseNode[AgentState]):
    """Stops the turn when the person's message or page context trips an injection pattern."""

    Outcome = ScreenOutcome

    def __call__(self, state: AgentState) -> dict[str, Any]:
        texts = [state.message_masked]
        if state.page_context is not None:
            ctx = state.page_context
            texts.extend(
                [
                    ctx.page_label,
                    ctx.entity_id or "",
                    *ctx.query.values(),
                    *ctx.visible_ids,
                    *ctx.summary.values(),
                ]
            )
        if any(t and matches(t) for t in texts):
            return {"injection_detected": True, "stop_reason": AgentStopReason.INJECTION}
        return {}

    def decide(self, state: AgentState) -> ScreenOutcome:
        if state.injection_detected:
            return ScreenOutcome.INJECTION_DETECTED
        return ScreenOutcome.CLEAR


screen_message = ScreenMessageNode()
