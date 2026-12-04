# ADR-0066: Tickets go straight to the team of the AI's category

**Status:** Accepted (2026-12-04), the owner's decision
**Date:** 2026-12-04
**Amends:** ADR-0017 (an unsure category went to a person first), ADR-0060 (a failed agent
hand-off went to HITL), ADR-0064 and BR-F2-06 (the AI's unconfirmed guess never picked a team),
ADR-0031 and BR-F2-04 (only a lead moved a ticket between teams), F15 FR-F15-017
**Keeps:** ADR-0001, ADR-0003, ADR-0005, ADR-0006, ADR-0049's `is_routable`, the rollout flag (ADR-0051)

## Context

A ticket the AI was unsure of waited in a review queue before any team saw it. The owner wants it
to reach a team at once: if the team is wrong, the person holding the ticket sends it to the right
one.

## Decision

1. A doubt no longer stops routing. A weak category, a low trust score, weak evidence, a missing
   proposal or a failed agent hand-off is recorded as the decision's `reason_code`, and the ticket
   takes the `auto_route` branch to the team of Jev's category.
2. With no category to use (none chosen, outside the set, an unusable set, not routable, ai-engine
   down) the ticket goes to the fallback team.
3. Security holds a ticket whose masking failed, and one the agent handed off for an injection, a
   mask failure or a secret: `block`, with an alert, like an injection or critical PII. Alerts are
   how security releases a ticket, so each reason has an alert kind.
4. A runbook proposal still goes to HITL (ADR-0006); its ticket gets Jev's category and team. With
   doubtful evidence it keeps going to `low_confidence`, where nothing offers the runbook.
   A proposal kind the router does not know still goes to a person.
5. A ticket's owner moves it to any team. A changed category also moves it into that category's
   workflow while it is still at a handoff status. A ticket security holds leaves its team only
   by its lead or a supervisor.
6. `manage.py route_waiting_reviews` routes tickets already waiting, from their stored signals.
   It skips claimed, owned, held-back and security's tickets.

## Consequences

- More tickets reach the wrong team first, and their clocks run while they move.
- A wrongly categorised sensitive ticket can be read by that team before it is moved.
- `classification.min_confidence` and `t_route` only label a decision now.
- While the NER model is down, every new ticket fails masking and so goes to security.
- Auto-route agreement now includes doubtful routes, so its figures are not comparable with
  earlier ones.
- Golden cases and agent traces that expect `hitl` for a doubt need a relabel by a reviewer other
  than the author. No floor is lowered.

## Rejected

- **Opening a review beside the route.** It brings back the wait this removes.
- **Treating the mask-failed queue as security's.** A held comment on a ticket at work uses that
  queue, and one unreadable comment would hand the whole ticket to security.
