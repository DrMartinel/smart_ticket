# ADR-0072: A runbook proposal is advice for the resolver, not a review

**Status:** Proposed (2026-12-05); its "a runbook never runs by itself" was superseded by ADR-0079 (2026-12-18) and restored by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29)
**Date:** 2026-12-05
**Supersedes:** ADR-0006 (runbook execution always goes through HITL)
**Builds on:** ADR-0038 (the runbook catalog and its executors), ADR-0066 (route straight to the AI's category)

## Context

ADR-0006 sent every `RunbookProposal` to the `runbook_approval` review
queue, so that no runbook ran without a person. While that item was open
the ticket sat in the review step: staff could not move it or reply in
public, and it had no owner working on it.

In practice a runbook is a small "how to" step: reset a password, add
someone to a group. The person who owns the ticket is the one who knows
whether it fits, and they could already run any approved catalog runbook
on their ticket themselves (`execute_on_ticket`, F12). Parking the ticket
in a queue added a hand-off without adding a better judge.

What ADR-0006 protected still holds: nothing the AI proposes runs by
itself.

## Decision

- The router treats a `RunbookProposal` like any other proposal: the
  ticket routes to the team of Jev's category (`auto_route`), and a doubt
  is recorded as the reason (ADR-0066). The router opens no
  `runbook_approval` item and the decision carries no payload to run.
- The suggestion stays on the AI run. The ticket detail shows it as
  `ai.proposed_runbook` (`proposed_runbook_id`, `proposed_payload`), and
  the console's Runbooks tab offers it beside the catalog form: "Use this
  runbook" fills the form with the AI's values, which the resolver checks
  and edits before pressing Run.
- A runbook runs only when a person with `runbooks:execute` presses Run,
  through `execute_on_ticket`, which still refuses an inactive or
  unapproved catalog runbook and a payload that does not fit.
- `runbook_approval` items that already exist no longer hold a ticket in
  review (`Ticket.open_review` leaves them out). They can still be decided
  from the Runbooks tab, through the old review-item route, which keeps its
  approval checks until those items are gone.

## Consequences

- A runbook ticket is worked like any other from the start: it has a team,
  an owner, replies and moves.
- There is no second person on a runbook any more. The owner's own press
  of Run is the approval, as it already was for a runbook they chose from
  the catalog.
- `runbook` still has no rollout flag: there is nothing automatic to turn
  off.
- The review-item execute route, the `runbook_approval` queue and the
  agent's draft actions on those items are now dormant. Removing them is
  separate work.
