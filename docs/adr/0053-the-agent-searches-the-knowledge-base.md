# ADR-0053: The agent searches the knowledge base without opening a ticket

**Status:** Proposed (2026-11-27). The owner approved the plan and its four
answers the same day (*Decided with this ADR*); built on branch
`claude/jev-decides-agent-steps`.
**Date:** 2026-11-27
**Builds on:** ADR-0005 (thresholds read Jev's score only), ADR-0012
(ai-engine is the only model client), ADR-0015 and ADR-0026 (Jev reranks),
ADR-0021 (retrieval drafts first), ADR-0036 (a page's authority), ADR-0046
(the agent acts as the user, through tiered routes), ADR-0052 (Jev decides
each step)
**Touches:** core-api `apps/kb/services/search.py`, `apps/requester/views.py`,
`infrastructure/dtos.py`, `infrastructure/ai_engine.py`; ai-engine
`graph/search.py`, `main.py`, `schemas.py`, `agent/tools/chat.py`,
`core/prompts/agent_decide.v7.json`, `agent_write.v4.md`

## Context

The chat agent's only way into the knowledge base was `ask_helpdesk`
(`POST /api/chat/ask`). That submits the person's question as a chat ticket
and runs the whole triage pipeline on it: retrieval, the proposal, the
router. Using it to learn how to deal with a problem, the way the owner
wanted the agent to (enriching its context rather than answering one kind of
question), opens a ticket in the person's list each time and, with
`requester_questions` off or on a hard gate, sends one to staff.

## Decision

1. **A search route that reads only.** `POST /api/requester/kb/search`
   (`requester:chat`, agent tier `read`) masks the query inline with both
   tiers, sends it to ai-engine, and returns the passages of authorized pages
   (`KbArticle.objects.authorized()`), best first, with Jev's score. It writes
   nothing: no ticket, review item, routing decision or audit row.
2. **The helpdesk's own retrieval.** ai-engine's `POST /v1/kb/search` runs
   `search_graph`: the triage graph's injection screen, `mask_guard`,
   `draft_answer`, `hybrid_retrieve`, `candidate_pool` and `rerank`, unchanged,
   and nothing after them. The only score returned is Jev's (ADR-0005).
3. **Every failure refuses with a code.** A query whose masking failed never
   leaves core-api (422 `kb_search_mask_failed`); an injected query is refused
   (422 `kb_search_refused`); an unreachable ai-engine or a failing model or
   Jev is 424 `kb_search_unavailable`. Under the agent, a refusal is a tool
   result like any other, and a failure hands off as a tool failure does.
4. **A tool for the agent's own lookups.** `search_knowledge` (chat, `read`)
   shows each passage as untrusted text, so the injection screen reads it.
   `ask_helpdesk` stays for an IT question the person wants the helpdesk to
   answer: its governed answer and page are shown to them, and it can lead to
   a ticket.

## Decided with this ADR (owner, 2026-11-27)

1. Only pages with auto-reply authority are returned.
2. The chat tool now, under `requester:chat`; a console tool later, under
   `kb:pages:read`.
3. `search_knowledge` for the agent's lookups, `ask_helpdesk` for the
   person's question.
4. This ADR records it, apart from ADR-0052.

## Consequences

- Each search costs what a ticket's retrieval costs: the draft model, the
  embedder, the cross-encoder and one Jev call. It needs `vllm-embed` and, with
  `SHORTLIST_PROVIDER=vllm`, `vllm-rerank`.
- The agent may base what it tells the person on the passages, naming the page
  (`agent_write.v4` rule 13). That is the model's prose, not a governed
  auto-reply: the passage is approved text, the reply around it is not.
- A route under `/api/requester/` keeps BR-F17-28: the chat's tools reach only
  the person's own routes.

## Amendment (2026-11-27): no helpdesk tools; the agent puts the ticket forward

The owner chose to remove the helpdesk from the agent. With
`search_knowledge` the agent reads the knowledge base itself, and a ticket
the person may want is the agent's to offer, not the helpdesk's
`suggest_ticket`.

1. **The four helpdesk tools go.** `ask_helpdesk`, `get_chat_turn`,
   `answer_clarification` and `request_ticket` leave the chat agent's tools.
   The other three only act on a chat question `ask_helpdesk` opened. Their
   routes (`/api/chat/ask`, `/api/chat/tickets/{public_id}`, `/clarify`,
   `/create-ticket`) stay for the chat app's own help box, at agent tier
   `none`; the `self` tier now has no route.
2. **The agent offers the ticket by handing off.** `hand_off` gains
   `proposed_reason`: `change` (a change none of the tools makes,
   `agent_needs_staff`, the default) or `unresolved` (the reads and the
   knowledge base did not resolve the problem, including when no page fits,
   the new `agent_unresolved`). Both are on-purpose hand-offs (`ON_PURPOSE`):
   the turn keeps the model's text and its summary for staff, code adds what
   was checked, and the person opens the ticket with the turn's "Open a
   ticket" button; the router sends it to a person under that reason. A
   separate code keeps "we couldn't solve it" apart from "we can't make that
   change" on the dashboard.
3. **Prompts.** `agent_decide.v8` (no helpdesk `when` texts, `hand_off` for
   both reasons), `agent_write.v5` (the hand-off names its reason and says
   what was checked) and, for the model decider, `agent.v6`.
4. **Left for a separate change.** `AGENT_ASK_WAIT_SEC`,
   `AGENT_ASK_POLL_INTERVAL_SEC` and `agent.max_free_reads_per_step` existed
   for `ask_helpdesk`'s polling and have no user now.

## Amendment (2026-11-28): a reply after no page fit offers a ticket

When an agent turn on the chat replies without a card, and every
knowledge-base search it made found no page (or failed), the turn offers its
person a ticket, as an on-purpose hand-off does. Code decides it from the
pages the searches returned (`agent_turns.kb_pages_found`, migration
`agent/0010`), not the model. As for a ticket, the search returns no passages
when Jev's total is under `retrieval.floor`, and a passage counts as found
only at the confidence an auto-reply needs (`retrieval.min_rerank_confidence`):
below it a person takes the question, as triage sends it to one. in the live runs the agent replied "no page
covers it" instead of handing off in every round (HO-F15-17), and whether a
person wants a ticket for that is theirs to press. A ticket opened this way
carries `agent_unresolved`. HO-F15-17 checks the offer (`offers_ticket`), not
the turn's end state. Owner's approval: 2026-11-28.
