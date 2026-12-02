"""
LLM inference node — spec §6.2 `infer`. Builds the prompt from retrieved
chunks and few-shots, calls the LLM client, and parses the reply into
`LLMProposalEnvelope`. A parse failure is not an exception: `proposal` stays
None, and core-api sends a run with no proposal to HITL as `schema_invalid`.
"""

from __future__ import annotations

from typing import Any

import json
import logging

from pydantic import ValidationError

from ai_engine.graph.nodes.infer.proposals import (
    LLMProposalEnvelope,
    RouteProposal,
    RunbookProposal,
)
from ai_engine.graph.state import TriageState
from ai_engine.graph.ticket import RunbookOption

from ai_engine.graph.build.node import BaseNode
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError
from ai_engine.core.prompts import PROPOSE_PROMPT

logger = logging.getLogger(__name__)

# The shape every reply must take, for the server to decode against. Without
# it the model was free to write any JSON: a `clarify` without its
# `rationale`, or "security" as the `proposed_intent` (evals/HISTORY.md
# 2026-10-04 (4)), each a schema failure sent to a human. The reply is still
# validated below: a server that ignores the schema fails safe.
_PROPOSAL_SCHEMA = LLMProposalEnvelope.model_json_schema()


def _format_runbook(r: RunbookOption) -> str:
    fields = ", ".join(r.required_fields) if r.required_fields else "(none)"
    parts = [
        f"- code={r.code} | title={r.title} | required_fields=[{fields}] | target_rule={r.target_rule} | risk={r.risk}"
    ]
    if r.allowed_groups:
        parts.append(f"allowed_groups={r.allowed_groups}")
    return " | ".join(parts)


class InferNode(BaseNode[TriageState]):
    def __call__(self, state: TriageState) -> dict[str, Any]:
        ticket = state.ticket
        excerpts = "\n\n".join(
            f"[kb_slug={c.article_slug}, chunk_id={c.chunk_id}]\n{c.content}"
            for c in state.reranked
        )
        examples = "\n\n".join(
            f"Input: {f['input_text']}\nOutput: {json.dumps(f['output_json'], ensure_ascii=False)}"
            for f in state.fewshots
        )
        catalog_text = (
            "\n".join(_format_runbook(r) for r in state.runbooks)
            if state.runbooks
            else "(none available — do NOT propose intent 'runbook'; use 'route_to_team' instead)"
        )

        earlier = ticket.earlier_turns()
        user_prompt = (
            f"## Available runbooks\n{catalog_text}\n\n"
            f"## KB excerpts\n{excerpts or '(no relevant excerpts found)'}\n\n"
            f"## Few-shot examples\n{examples or '(none available)'}\n\n"
            + (f"## Earlier in this conversation\n{earlier}\n\n" if earlier else "")
            + f"## Ticket\nSubject: {ticket.subject_masked}\nBody: {ticket.body_masked}"
        )

        try:
            result = clients.chat.complete(
                PROPOSE_PROMPT,
                user_prompt,
                schema_name="triage_proposal",
                schema=_PROPOSAL_SCHEMA,
            )
        except AllLLMDownError:
            return {"proposal": None, "degraded_reason": "all_llm_down"}

        update: dict[str, Any] = {
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd": result.cost_usd,
            "model_used": result.model,
        }

        try:
            parsed = json.loads(result.text)
            proposal = LLMProposalEnvelope(root=parsed)
            if isinstance(proposal.root, RunbookProposal):
                known = {r.code for r in state.runbooks}
                if proposal.root.runbook_id not in known:
                    logger.warning(
                        "infer: LLM proposed unknown runbook_id=%r (known=%s); downgrading to route_to_team",
                        proposal.root.runbook_id,
                        sorted(known),
                    )
                    proposal = LLMProposalEnvelope(
                        root=RouteProposal(
                            proposed_intent="route_to_team",
                            rationale=(
                                f"Ticket requests an action ({proposal.root.runbook_id}) "
                                "with no matching live runbook in the catalog."
                            ),
                            self_confidence=proposal.root.self_confidence,
                        )
                    )
            update["proposal"] = proposal
        except (json.JSONDecodeError, ValidationError, TypeError) as e:
            logger.warning("infer: LLM output failed schema validation: %s", e)
            update["proposal"] = None

        return update


infer = InferNode()
