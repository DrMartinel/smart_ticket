# ADR-0059: The agent drafts the ticket its person sends

**Status:** Proposed (2026-11-29). The owner chose the design the same day
(*Owner's answers*); built 2026-11-29.
**Date:** 2026-11-29
**Amended by:** ADR-0073 (every offered ticket is drafted; decision 3's
"otherwise the turn's message" now holds only for injection hand-offs and a
failed draft)
**Amends:** F15 AC-F15-14 ("the ticket's subject and body are her message")
and BR-F15-14 (a hand-off ticket holds the turn's message)
**Builds on:** ADR-0001 (code decides), ADR-0046 (the agent acts only as the
person), the F15 hand-off on purpose (BR-F15-20..25), ADR-0019 (masking)
**Touches:** ai-engine `HandOff` and `agent.v11` / `agent_write.v11`; the
agent wire response; core-api `AgentTurn`, `open_ticket`, `TicketIntake` and
the ticket detail; the chat's ticket cards and the console's ticket page

## Context

A ticket an agent turn offers was opened with the turn's last message as its
subject and body. After a few turns ("I can't open a shared folder", "Which
one?", "Finance Reports"), the ticket said only "Finance Reports", and the
technician had to ask again. The agent already wrote a summary for staff
(`proposed_handoff_summary`), but not the ticket itself, and staff could not
see the conversation that led to the ticket.

## Decision

1. **A hand-off on purpose drafts the ticket.** `needs_staff` and
   `unresolved` hand-offs carry `proposed_ticket_subject` and
   `proposed_ticket_body`, written in the person's language as the person
   would, from their own messages and what the agent checked, keeping
   placeholders and copying nothing from untrusted text. A hand-off without
   them is invalid and asked again, as a missing summary is.
2. **The person checks it and sends it.** The chat's ticket card shows the
   draft (or, with none, the turn's message) as an editable subject and body;
   "Open a ticket" sends what is in the fields. The ticket is what the person
   sent, masked inline through the same path as a submitted ticket: the
   conversation's placeholders are kept, new personal data is masked, and a
   masking failure stores the ticket at `mask_failed`, never as "no PII".
3. **Code decides what is kept.** core-api stores a draft only on an
   on-purpose hand-off, only when it would pass as a submitted ticket
   (`TicketIn`), and not after a result the injection screen flagged (that
   turn becomes `agent_injection_in_result`). Otherwise the turn's message is
   offered.
4. **Staff read the conversation, not a copy of it.** The ticket detail shows
   the agent conversation's turns up to and including the one that handed
   off (`agent_conversation`), masked; a turn whose masking failed or that
   held critical data shows no message. Nothing said after the hand-off is
   shown. The ticket body holds no transcript.

## Consequences

- The ticket's body, which triage and Jev read, may be text the model wrote.
  It is text the person saw and sent in their own name, and the person's own
  words stay readable in the linked conversation.
- AC-F15-14 now reads: the ticket is what the person sent, the draft as they
  left or changed it, or their message when no draft was written.
- Old turns, failure hand-offs and the "no page fits" reply have no draft and
  offer the turn's message, as before, now editable.
- `POST /api/agent/turns/{id}/ticket` takes a body: `{}` for the ticket as
  offered, or both `subject` and `body`.
- agent.v11 and agent_write.v11 are eval-gated like every prompt; the agent
  eval (TODO 23) has not run on them.

## Owner's answers (2026-11-29)

1. The person sees the drafted ticket and can change it before it opens.
2. The ticket does not quote the conversation; it links to it, and a
   technician reads the conversation on the ticket.
3. A ticket with no draft offers the turn's message, as before.

## Alternatives considered

- **Open the drafted ticket straight away.** Faster, but the person would
  send text in their name without seeing it.
- **Paste the conversation under the draft.** Every ticket would carry a
  transcript triage then reads; the link gives staff the same without it.
- **Draft in core-api from the turns.** core-api would need its own model
  call; the agent already holds the conversation and writes the summary.
