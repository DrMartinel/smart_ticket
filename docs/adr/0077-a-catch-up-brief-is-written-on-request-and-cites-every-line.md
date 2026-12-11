# ADR-0077: A catch-up brief is written on request and cites every line

**Status:** Accepted (2026-12-11; the owner chose the design the same day, F21 §k); built 2026-12-11.
**Date:** 2026-12-11
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0012 (ai-engine is the only model client),
ADR-0051 (a flag alone makes a feature live), ADR-0068 (tickets are read by the department that handles them),
ADR-0073 (a draft written when a person asks), ADR-0076 (post-handoff help is shown, never used), BR-X-05, BR-X-07
**Touches:** core-api `apps/tickets` (`domain/brief.py`, `services/catch_up.py`, `ticket_briefs`,
`ticket_brief_feedback`), `/api/tickets/{public_id}/brief` routes, `AIEngineClient.brief`, `FlagBranch.CATCH_UP_BRIEF`,
`thresholds.yaml` `brief:`; ai-engine `POST /v1/tickets/brief`, `TicketBriefer`, `ticket_brief.v1`,
`BRIEF_CLIENT_PROVIDER`, `BRIEF_PROMPT_VERSION`; admin-console `CatchUpCard`
**Spec:** [F21](../requirements/phase-2/06-F21-catch-up-brief.md)

## Context

A ticket passed between teams, reopened or left with a long thread costs its next owner time to read. A model can
condense it, but a summary is the kind of model output that is easy to trust and hard to check: a plausible
invented step ("password was reset") reads exactly like a real one. Summaries also cost a model call each, and
written on every reassign most would never be read.

## Decision

1. **On request only.** A brief is written when a person presses Brief me on the staff ticket page, and at no
   other time: no task, event subscriber, notice or agent tool writes one. A stored brief is reused until the
   ticket has a newer comment or event.
2. **This ticket's record only.** The input is the ticket's masked subject and body, its visible comments
   (`body_masked`, never hidden, discarded or mask-failed) and an allowlist of its domain events projected by code
   into fixed fields; never an event's free-text data, another ticket, the KB, the cloud, or revealed PII.
3. **Cite or drop.** The model answers in three fixed sections and each line names the input refs it rests on.
   Code keeps a line only if every ref was sent and not withheld, it fits the length cap, and the regex tier of
   masking finds nothing in it. A brief with no line left is a failure (`brief_unsupported`), not an empty brief.
4. **Untrusted input is withheld.** ai-engine runs each item through the agent's injection screen; a flagged item
   never reaches the model, and the card says how many were left out.
5. **Shown, never used.** No router input, signal, review decision, triage prompt, workflow or event rule, or SLA
   clock reads a brief; an import test enforces it. LLM-written fields are `proposed_happened`, `proposed_tried`,
   `proposed_waiting`.
6. **Failure is shown in place.** An unreachable ai-engine, a model failure or an ungrounded brief is a stored
   `failed` row with its code; the page loads and the ticket is unchanged.
7. **Behind a flag, on by default** (`catch_up_brief`, ADR-0051), and measured by an Accurate / Wrong press per
   brief per person and an eval suite of golden threads that enters the gate after its first run.

## Consequences

- One model call per press that has something new to summarise; nothing is spent on briefs nobody asks for.
- The reassign notice does not carry a brief; the button is highlighted on reassigned, reopened, escalated and
  long tickets instead.
- Cite-or-drop catches a line pointing at nothing, not a line that misreads what it cites. That is what the
  Accurate / Wrong presses and the eval's reviewed labels measure.
- `ticket_brief.v1` is eval-gated like every prompt; no eval has run on it.
- A new prompt version reaches a ticket only when it has new activity: core-api cannot see ai-engine's prompt version
  without asking, and asking would cost the model call reuse exists to save.

## Alternatives considered

- **Write on page view, cached.** Every eligible view would pay for a brief, read or not.
- **Write on the reassign, reopen or escalate event.** The brief would be ready and could go in the notice, but
  every trigger would pay, and a background model call on an event is a path no person started.
- **Check the JSON shape only.** Simpler, but nothing would catch an invented step.
- **Also read the requester's chat or similar tickets.** More context, but the brief stops being "what happened on
  this ticket"; similar tickets belong to the next-step proposal.
