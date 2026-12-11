# ADR-0076: Solved tickets are shown after handoff, never used before it

**Status:** Accepted (2026-12-10, the owner accepted F20 §k's recommended answers); not built.
**Amended by:** [ADR-0078](0078-a-reply-draft-is-written-on-request-and-a-person-sends-it.md) decision 2: a reply draft reads similar tickets when the resolver ticks them.
**Date:** 2026-12-10
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0068 (tickets are read by the department that handles
them), ADR-0051 (a flag alone makes a branch live), BR-X-05, BR-X-07
**Touches:** core-api `apps/tickets` (`TicketQuerySet.resolved_near`, `services/solved_before.py`,
`ticket_similar_uses`), `GET /api/tickets/{public_id}/solved-before` and its `helped` routes, `FlagBranch.SOLVED_BEFORE`,
`thresholds.yaml` `solved_before:`; admin-console ticket page; ai-engine console tool `find_similar_tickets`
**Spec:** [F20](../requirements/phase-2/06-F20-solved-before.md)

## Context

All AI help today comes before handoff. After it, a resolver has no way to find how the desk fixed the same
problem before, though every ticket is already embedded. A list of similar resolved tickets is cheap to build. The
same list fed into triage would be another matter: it would change what the model is asked and could steer a
category or a branch from other people's tickets, with no eval behind it.

## Decision

1. **Shown, not used.** Similar resolved tickets are shown to a person on the staff ticket page, and to the
   console assistant acting as that person, after handoff. No router input, signal, review decision, triage prompt
   or `proposed_*` field reads them; an import test fails if the router or the pipeline reaches
   `solved_before`.
2. **One plain comparison orders them.** Cosine similarity of stored embeddings from the same model, at or above
   `solved_before.min_similarity`, highest first. No category filter or boost, and no LLM ranking or summary.
   A reopen or a low rating labels a row and never moves it.
3. **Only what the viewer may already read.** Candidates pass `Access.ticket_filter(TICKETS_READ)`; text is the
   masked text as stored, never a hidden or discarded comment, never revealed. In the assistant's tool result the
   text is untrusted and goes through the projection's injection screen.
4. **Unknown is not empty.** A ticket with no embedding, or a failed search, says so with its code; "nothing
   similar" is shown only when the search ran and found none. Neither blocks the page.
5. **Measured before it is trusted.** A "This helped" press is stored per (ticket, source, person) with the
   similarity at the time; the floor is set from those presses by pull request.
6. **Behind a flag, on by default** (`solved_before`, ADR-0051).

## Consequences

- Triage, routing and every eval gate are unchanged.
- Using similar tickets before handoff (in the proposal prompt, as few-shot examples, or as a routing signal)
  needs a new ADR that supersedes point 1, and an eval run that shows the effect.
- The floor (0.75) and the "very close" band (0.85) are assumptions until presses exist.

## Not decided

Counting panel views for a "helped" rate; showing the panel in the review stage; a requester's own earlier tickets
as a separate list.
