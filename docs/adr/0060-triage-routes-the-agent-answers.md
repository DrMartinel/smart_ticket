# ADR-0060: Triage routes; the agent answers

**Status:** Accepted (2026-11-30), the owner's decision ("remove it, we don't need
that, the AI will be the one who drafts the ticket")
**Date:** 2026-11-30
**Supersedes:** ADR-0016 (the `clarify` branch) and ADR-0023 (the requester
answers the clarifying question); the auto-reply branch of spec §8 and its
gates in spec §12.2–§12.3
**Amends:** ADR-0002 (KB authority now gates what the agent's knowledge-base
search shows, ADR-0053, not an auto-reply); F15 FR-F15-017 (a hand-off ticket
always went to HITL); F9 (the `auto_reply` and `requester_questions` flags)
**Builds on:** ADR-0001 (code decides), ADR-0006 (runbooks always go to a
person), ADR-0046 (the agent), ADR-0053 (the agent searches the KB), ADR-0059
(the agent drafts the ticket its person sends)
**Touches:** core-api `router.py`, `pipeline.py`, `trust_scorer.py`, the chat,
rollout, lifecycle, reports and metrics apps, `thresholds.yaml`; ai-engine's
proposal, signals and triage graph; both frontends; the eval suites

## Context

Spec v2 built triage to do everything for a ticket a person typed into a form:
answer it from the KB (`auto_reply`), ask which page was meant (`clarify`),
route it, or hand it to a person. Since F15 the chat agent stands in front of
every requester. It searches the approved KB itself (ADR-0053), asks its own
follow-up questions, reads the cloud, and drafts the ticket only when a person
is needed (ADR-0059). No page posts to `/api/tickets/submit`, and
`/api/chat/ask` was removed (2026-11-29).

That left two pipelines answering the same question. `auto_reply` and `clarify`
could no longer fire for a chat ticket: every one carried
`agent_handoff_reason`, which the router's fifth hard gate sent to HITL before
any branch was weighed. The hold-for-requester path (`awaiting_requester`,
"create ticket", `release_to_support`) could only be reached by `/api/chat/ask`.
The same gate also kept a ticket the person had confirmed with nothing gone
wrong from reaching its team: a `compute` ticket Jev was sure of waited in
`low_confidence` like a tool failure.

## Decision

1. **The router has four branches:** `block`, `escalate`, `hitl`, `auto_route`.
   `auto_reply` and `clarify` are gone, with their reason codes
   (`kb_not_authorized`, `quote_*`, `negation_mismatch`, `rerank_disagrees`,
   `rerank_low_confidence`, `trust_below_auto_threshold`, `clarify_*`) and the
   `clarification` review queue.
2. **The LLM proposes one of three shapes:** `route_to_team`, `runbook`,
   `insufficient_context` (`propose.v11`). With no quote to check, the
   validator node and the generation signals go on both sides of the wire.
   `quote_match_ratio` and `quote_source_in_topk` were already skipped for
   every proposal still scored, and `negation_consistent` was always 1.0 for
   them, so its weight moves into the trust model's intercept (-3.4 to -2.6):
   every stored route and runbook score recomputes unchanged.
3. **A hand-off the person confirmed is routed like any ticket.** Of the
   `agent_*` reasons, only `agent_needs_staff` and `agent_unresolved`
   (`AGENT_ROUTABLE_HANDOFFS`) pass the fifth hard gate; every other one (a
   step limit, a failed tool, masking, injection, a guard refusal) still goes
   to HITL with its reason, whatever ai-engine proposed. A routed hand-off
   still needs every later check: the retrieval floor, a confident routable
   category, `t_route`, and the `auto_route` flag. One that fails them goes to
   HITL with the router's own reason; the ticket keeps `agent_handoff_reason`.
4. **Chat tickets are never held.** `awaiting_requester`, `held_decision`,
   `TicketClarification`, `release_to_support`, and the chat routes that
   served them (`GET /api/chat/tickets`, `.../create-ticket`, `.../clarify`,
   `POST /api/chat/conversations/{id}/end`) are removed. The chat keeps
   `GET /api/chat/tickets/{public_id}`, which it polls for a hand-off ticket's
   state (`thinking`, `with_support`).
5. **`POST /api/tickets/submit` is removed, with `requester:submit`.** Every
   ticket comes from the agent (ADR-0059) or a late reopen, which opens a
   linked ticket through `ticket_intake.submit` and so takes every branch.
6. **KB authority stays.** `auto_reply_allowed`, the SHA-256 pin, the
   authority queue and `retrieval.min_rerank_confidence` keep deciding which
   pages the agent's search may show (ADR-0053).
7. **What only existed for these branches goes too:** the `auto_reply` and
   `requester_questions` rollout flags and their gates, the gate values a
   requester entered (only the holdout precision used them),
   `routing.t_auto`, `routing.quote_match`, the `clarification` thresholds,
   the auto-reply split of CSAT, the reopen-after-auto-reply and
   hallucination-catch metrics, the graph-health auto-reply counts, the
   `ask_helpdesk` receipt link, `rerank_resolves.v1` and `QUOTE_FUZZY_THRESHOLD`.
8. **Stored rows are kept and handed to people.** A migration moves every
   ticket still in `awaiting_requester` to `pending_review` with a
   `low_confidence` review item, and every open `clarification` item to
   `low_confidence`. Decisions, AI runs and transfers that name a removed
   branch, reason or status stay as written; the `auto_replied` and
   `awaiting_requester` statuses are deleted only from workflows no ticket or
   transfer names. The move writes a `Transfer` and its audit row and links
   the review item to the ticket's latest AI run, but starts no SLA clock:
   the clocks need the live policy service, which a migration can't call.

## Consequences

- **The eval gate changes.** `auto_reply_page_precision` (spec §12.3's
  absolute floor), `auto_reply_precision` and `quote_validation_precision`
  measure branches that no longer exist; their suites
  (`test_quote_validation`, `test_multi_turn`) and the floor in `report.py`
  are removed, and their metric names are kept in the history registry as
  retired. This is not a floor lowered to make CI green (rule 9): the branch it
  guarded is gone. `test_end_to_end` reports branch accuracy over the golden
  cases whose expected branch still exists and counts the rest apart.
- **The golden set still labels 600-odd cases `auto_reply` or `clarify`.**
  Relabelling them needs a reviewer other than the author (rule 9) and is left
  open (docs/TODO.md).
- **`propose.v11` has not been through the eval gate.** A full run is needed
  before the prompt counts as measured.
- **More tickets act live.** With ADR-0051's flags on, a confirmed hand-off Jev
  is sure of is assigned to its team with no person in between. `t_route` is
  still a hand-set placeholder (TODO 28).

## Not done here

The review form's `edit_and_send` action and `kb_verdict` field, both written
for reviewing an auto-reply draft, stay in core-api's `DecideIn` for stored
decisions; the console no longer offers them.
