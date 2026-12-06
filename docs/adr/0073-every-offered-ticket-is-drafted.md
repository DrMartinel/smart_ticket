# ADR-0073: Every ticket the chat offers is drafted

**Status:** Proposed (2026-12-05). The owner chose the design the same day
(*Owner's answers*); built 2026-12-05.
**Date:** 2026-12-05
**Amends:** ADR-0059 decision 3 and owner's answer 3 ("a ticket with no
draft offers the turn's message")
**Builds on:** ADR-0059 (the agent drafts the ticket its person sends),
ADR-0053 (a reply whose searches found no page offers a ticket), ADR-0012
(ai-engine is the only model client)
**Touches:** ai-engine `POST /v1/agent/ticket-draft`, `TicketDrafter` and
`ticket_draft.v1`; core-api `AgentTurns.draft_ticket`,
`AgentTurn.ticket_draftable` and `POST /api/agent/turns/{id}/ticket-draft`;
the chat's ticket card

## Context

Under ADR-0059, only a hand-off the model chose (`needs_staff`,
`unresolved`) drafts its ticket. Every other turn that offers a ticket (a
hand-off on a limit, a low-confidence step, a model or tool failure, an
unmet guard, an unreachable ai-engine, and a reply whose searches found no
page) offers the turn's last message as subject and body. After a few turns
that message is often a fragment ("Finance Reports"), the problem ADR-0059
was written to fix.

## Decision

1. **A ticket offered without a draft is drafted when the chat shows its
   card.** The card's `ticket_draft.draftable` says the chat may ask;
   `POST /api/agent/turns/{id}/ticket-draft` asks ai-engine once and stores
   the draft in the turn's `proposed_ticket_subject` and
   `proposed_ticket_body`, where an on-purpose hand-off keeps its own.
   Asking again, or for a turn that already has a draft, changes nothing.
2. **The draft reads the conversation, never a tool result.** core-api sends
   the earlier turns the agent itself would carry (masked messages and
   replies) and the offering turn: its message, and its own reply only when
   it replied or handed off on purpose and read no text the injection screen
   flagged. ai-engine's `ticket_draft.v1` writes it with the agent's model,
   in the person's language, keeping placeholders.
3. **Code decides what is kept.** A draft is stored only when it would pass
   as a submitted ticket (`TicketIn`) and the turn still offers a ticket and
   has none. A hand-off on an injection (`agent_injection_detected`,
   `agent_injection_in_result`) is never drafted: it offers the turn's
   message, as before.
4. **A failed draft changes nothing but the text on offer.** ai-engine down,
   a model failure or an invalid draft leaves the turn's message on offer;
   the turn's state, reason and routing stay as they were, and the audit row
   of the ticket records `drafted: false`.

## Consequences

- One more call to the agent's model for each offered ticket the person
  sees, paid only when the card is shown, outside the turn's step and token
  caps.
- The card shows "Drafting your ticket…" with its fields disabled until the
  draft arrives or fails; an edit made before then is kept.
- `ticket_draft.v1` is eval-gated like every prompt; no eval covers it yet.

## Owner's answers (2026-12-05)

1. Injection hand-offs keep the turn's message.
2. The draft is written when the chat shows the card, not when the turn
   ends.

## Alternatives considered

- **Draft when the turn ends.** The card would show the draft at once, but
  every offering turn would pay for a draft, seen or not.
- **Draft inside the agent graph on every hand-off.** It would miss the
  hand-offs core-api decides (an unreachable ai-engine, a timed-out turn)
  and the reply that found no page, which ai-engine cannot tell apart.
- **Draft injection hand-offs too.** The draft would be written from text
  the screen flagged; the turn's message is the person's own words.
