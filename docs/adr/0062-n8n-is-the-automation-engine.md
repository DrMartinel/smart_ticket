# ADR-0062: n8n is the automation engine; core-api emits events and governs every write

**Status:** Superseded (2026-12-01) by [ADR-0063](0063-an-event-bus-and-auto-transitions.md). The owner decided workflow automation stays internal to core-api: the widened event catalog (F18 step 1) and business-time idle timers (moved into `apps/lifecycle`) are kept, while n8n, `apps/automation` (principals, tokens, write gate), `Trigger.AUTOMATION`, and the `automation` rollout flag are retired.
**Date:** 2026-11-30
**Builds on:** ADR-0001 (code decides), ADR-0028 (moves only through the
engine), ADR-0033 / F4 (the event catalog and signed webhooks), ADR-0045
(URN permissions and scoped grants), ADR-0046 (a tier on every route),
ADR-0051 (a flag alone makes a branch live)
**Keeps:** ADR-0006 (a runbook always reaches a person), ADR-0058 / 0061
(triggers choose a ticket's workflow at handoff), ADR-0059 (every ticket
comes from the agent or a late reopen)
**Amended 2026-11-30 (F18 step 1):** the event catalog, the v1 payload and
the subscriber-only events live in `apps/notifications`, the outbox they
extend; `apps/automation` starts in step 2 with the principals and the gate.
**Amended 2026-12-01 (F18 step 2):** a principal is a staff user with the `automation` base
role (no permission of its own) holding one F14 custom role; hops come from the webhook message
an event was sent in, so there is no `automation_events` table.
**Touches:** a new core-api app `apps/automation` (from step 2), `apps/accounts`
(authentication, tiers), `apps/notifications` (payloads, subscriptions),
`apps/lifecycle` (`Trigger.AUTOMATION`), `thresholds.yaml` `automation:`,
compose (`n8n` under an `automation` profile), admin-console Admin ›
Automation

## Context

A workflow runs actions only when a ticket changes status or a custom
field. It has no conditions, no timers, no way to react to a reply, an SLA
breach or an incident, and an external system can only answer a call the
lifecycle made. The owner wants admins to build automation flows, not only
a board technicians move tickets on.

Three places the logic could live were weighed:

1. **Native rules in core-api** (event → conditions → actions): testable
   and audited here, but a second canvas to build and maintain, and every
   new condition or integration is our code.
2. **n8n as the engine:** n8n already has the canvas, branching, schedules,
   retries, credentials and hundreds of integrations. What it lacks is a
   safe way in.
3. **Native only, with n8n as one outbound action:** what exists today.

The owner chose 2.

## Decision

1. **n8n holds the automation logic.** Conditions, branches, delays and
   integrations are built in n8n. This repo ships no rule builder.
2. **core-api publishes events.** Every event is written in the
   transaction of the change it describes, masked, versioned and signed,
   and delivered at least once through F4's webhook subscriptions. The
   catalog widens to ticket lifecycle, conversation, time and SLA, and
   incident and security events (F18 §h.1). Time-based events (`ticket.idle`)
   come from a core-api sweep over admin-set idle timers, in business time.
3. **n8n writes only through core-api routes, as an automation
   principal.** A principal is a non-person identity with its own token
   (not a session), granted permissions only from an automation-grantable
   set. It never acts as a person.
4. **Every route declares an automation tier** (`NONE`, `READ`, `WRITE`),
   beside its agent tier; `NONE` is the default. A route without `WRITE`
   refuses an automation token whatever the principal holds.
5. **Workflows stay the state machine.** An automation's move is
   `Trigger.AUTOMATION`, governed like a person's: a strict workflow's
   transitions, rules and `before` actions apply.
6. **The gate refuses before the handler runs** when the `automation`
   rollout flag is off, the ticket is blocked or held by a security queue,
   the write's event chain is past `automation.max_hops`, the principal is
   over its rate, or the idempotency key was already used.
7. **Out of reach, whatever is granted:** routing decisions, categories
   before handoff, review decisions, security queues and release, PII
   reveal, access, rollout, thresholds, KB authority, runbooks, agent turns,
   opening tickets.

## Consequences

- Admins can build the flows F18 §a lists without a change to this repo;
  each new integration is an n8n node, not our code.
- The logic of a flow is not in this repo's tests. What the tests pin is
  the boundary: the events, their masking, the gate and the tiers.
- n8n becomes part of the stack (compose profile `automation`) and of
  on-call: a stuck flow is n8n's to show, a refused write is ours to audit.
- A loop between two flows is cut at `max_hops`, not prevented; the
  refused write is visible in Admin › Automation.
- The lifecycle's `trigger_n8n` action stays a synchronous gate on a move.
  Its callback output stays unused (F18 OQ-F18-09).
