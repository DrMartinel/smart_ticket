// What the triage pipeline's decisions mean, in a reviewer's words. The codes
// are core-api's `Branch` and `ReasonCode` (apps/tickets/domain/router.py).

import type { ReasonCode } from "@/lib/types/generated";

export const BRANCH_LABEL: Record<string, string> = {
  auto_route: "Routed automatically",
  hitl: "Sent to a person",
  escalate: "Escalated",
  block: "Blocked",
};

export const REASON_TEXT: Record<ReasonCode, string> = {
  injection_detected: "The message tries to give the assistant instructions (prompt injection), so it was not processed.",
  pii_critical: "It contains highly sensitive personal data, so only a person may handle it.",
  pii_mask_failed: "Personal data could not be removed reliably, so only a person may read it.",
  schema_invalid: "The AI's answer was malformed, so nothing it proposed was used.",
  mass_incident: "Many similar tickets arrived at once: this looks like an incident affecting many people.",
  retrieval_below_floor: "No knowledge-base page matched the question well enough to answer it.",
  trust_below_route_threshold: "Confidence was too low to route automatically.",
  insufficient_context: "The AI said the ticket did not give it enough to suggest an action.",
  category_low_confidence: "The AI was not sure which category this belongs to.",
  category_set_invalid: "The tag list has no security tag, or the AI chose a tag not on it.",
  category_not_routable: "Its category is not yet routed automatically; a person routes it.",
  tag_low_confidence: "The AI was not sure of the category. The ticket still went to that category's team.",
  tag_not_routable: "At least one matched tag is in shadow mode; a person routes it.",
  ai_engine_unavailable: "The AI service was unavailable, so it went straight to a person.",
  embedding_unavailable: "The search service was unavailable, so it went straight to a person.",
  budget_exceeded: "Today's AI budget is used up, so it went straight to a person.",
  all_llm_down: "The language model was unavailable, so it went straight to a person.",
  circuit_open: "The AI service was paused after repeated failures.",
  all_checks_passed: "Every check passed.",
  agent_step_limit: "The assistant used all its steps without finishing, so it handed the request to a person.",
  agent_tool_limit: "The assistant reached its limit of actions, so it handed the request to a person.",
  agent_budget_exceeded: "The assistant's budget for this request ran out, so it handed it to a person.",
  agent_tool_failed: "A system the assistant needed did not answer, so it handed the request to a person.",
  agent_tool_outcome_unknown: "The assistant could not tell whether a change it sent went through; check before trying again.",
  agent_injection_detected: "The message tries to give the assistant instructions (prompt injection), so it was handed to a person.",
  agent_injection_in_result: "Something the assistant read tried to give it instructions, so it stopped before changing anything.",
  agent_model_unavailable: "The assistant's language model was unavailable, so the request went to a person.",
  agent_schema_invalid: "The assistant's answer was malformed, so nothing it chose was used.",
  agent_off: "The assistant was switched off while the message was waiting, so it was not run.",
  agent_conversation_ended: "The conversation had ended before the message ran, so it was not run.",
  agent_token_refused: "The person's sign-in ended while the assistant was working.",
  agent_mask_failed: "Personal data could not be removed reliably, so the assistant did not read the message.",
  agent_pii_critical: "The message held a password or other secret, so the assistant did not read it.",
  agent_engine_unavailable: "The assistant was unavailable, so the request went to a person.",
  agent_needs_staff: "The person asked the assistant for a change it can't make from the chat, so it passed the request to a person.",
  agent_guard_unmet: "The assistant could not back its answer with what it had checked, so it stopped and passed the request to a person.",
  agent_decision_low_confidence: "The assistant was not sure enough of its next step, so it stopped and passed the request to a person.",
  agent_unresolved: "The assistant could not resolve the problem with its tools and the knowledge base, so it offered the person a ticket.",
  runbook_goal_not_reached: "An automatic fix was sent, but the server could not be confirmed running, so a person must look.",
  runbook_send_failed: "An automatic fix could not be sent, so a person must look.",
  runbook_outcome_unknown: "An automatic fix may have been sent, but its result is unknown, so a person must check what happened.",
  runbook_plan_paused: "An automatic fix failed several times in a row, so its plan stopped itself.",
  plan_ambiguous: "More than one automatic fix or server matched, so nothing was started.",
};

export const INTENT_LABEL: Record<string, string> = {
  no_runbook: "None fits; a person handles it",
  runbook: "A runbook may fix it: see Runbooks",
  insufficient_context: "Needs more information first",
};

export const QUEUE_LABEL: Record<string, string> = {
  pii_verify: "Check personal data",
  low_confidence: "The AI wasn't sure",
  injection: "Suspicious message",
  mask_failed: "Couldn't hide personal data",
  runbook_approval: "Approve an automatic fix",
};

export function reasonText(code: string): string {
  return REASON_TEXT[code as ReasonCode] ?? code.replaceAll("_", " ");
}
