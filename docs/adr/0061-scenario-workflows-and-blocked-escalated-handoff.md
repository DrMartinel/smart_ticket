# ADR-0061: Scenario workflows, and blocked and escalated tickets enter theirs

**Status:** Accepted (2026-11-30). The owner chose the design the same day.
**Date:** 2026-11-30
**Amends:** ADR-0058 (which statuses a ticket is handed off at; which
tickets enter a workflow at handoff), F8 (a blocked ticket stays in the
default workflow)
**Keeps:** ADR-0058 decisions on triggers, specificity, ties and the
fallback; F8's security queues, alerts and release (BR-F8-06)
**Builds on:** ADR-0028 (moves only through the engine), ADR-0049 (security
is the `is_security` flag, never the slug)
**Touches:** core-api `apps/lifecycle` (the handoff statuses, a data
migration), `apps/tickets/services/pipeline.py` (the `block` and `escalate`
branches)

## Context

Every installation had one workflow, Default. ADR-0058 lets a workflow's
triggers choose it at handoff, but no workflow besides Default shipped, so
every scenario (a mass incident, a prompt injection, a P1 ticket, a ticket a
reviewer handed off) ran through the same statuses.

Two scenarios could not be given a workflow at all:

- A **blocked** ticket (prompt injection, critical PII) stayed at `blocked`
  in Default: `blocked` was not a handoff status, and the pipeline did not
  call `enter_handoff_workflow` on the `block` branch. The review hand-off
  skips the security queues on purpose (F8), so no later step moved it.
- An **escalated** ticket entered a workflow only when a reviewer handed it
  off. One the router attached to a confirmed incident needs no review item,
  so it stayed in Default.

## Decision

1. **Four workflows ship**, seeded by `lifecycle/0011_scenario_workflows`,
   each with the pipeline statuses, its own working and completed statuses,
   the `open` transition policy and no actions:

   | Workflow | Base triggers |
   |---|---|
   | Security | `branch=block`; the active `is_security` category |
   | Mass incident | `branch=escalate` |
   | High priority | `priority=P1`; `priority=P2` |
   | Human-reviewed | `branch=hitl` |

   Each draws its own statuses as a line from the statuses its tickets arrive
   at to `closed`; a waiting status (High priority's `on_hold`, Human-reviewed's
   `waiting_on_requester`) is a two-way side state of `in_progress`, which
   moves on to `resolved` itself (`lifecycle/0012`).

2. **Precedence: Security > Mass incident > High priority > Human-reviewed >
   the fallback.** Two one-key triggers tie on the tickets both match
   (ADR-0058 refuses a tie), so the seed adds the two- and three-key
   triggers that send each such ticket to the workflow first in that order.
   `test_every_ticket_enters_the_workflow_precedence_gives_it` pins the
   order over every category, branch and priority.
3. **`blocked` is a handoff status**, and the pipeline calls
   `enter_handoff_workflow` after the `block` and `escalate` moves (the
   escalate call comes before `incidents.attach`, so an attached ticket
   enters too). The ticket keeps its pipeline status key: security release
   still finds it `blocked`, and the review and incident steps run as before.
4. **A strict workflow needs no way out of `blocked`.** A blocked ticket
   leaves only by security release, a system move; the way-out check keeps
   to the statuses a person moves a ticket on from.
5. **The seed stops instead of guessing.** If a workflow with one of the
   four names exists, or a trigger an admin made would tie with the seeded
   ones, the migration raises with the names or tickets, as 0009 did.

## Consequences

- A released blocked ticket stays in the Security workflow: its latest
  routing decision is still `block`, so a later review hand-off chooses
  Security again.
- Reviewed and held-back tickets go to Human-reviewed (or High priority for
  P1/P2) instead of Default. A workflow admin changes this by editing or
  deactivating the seeded triggers in Admin › Settings › Workflows.
- A failed move into the workflow degrades as before (ADR-0058): the
  ticket stays at its pipeline status in its current workflow with its
  review item, and a `category_workflow_skipped` row records the error.
