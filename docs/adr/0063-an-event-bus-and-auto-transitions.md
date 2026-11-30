# ADR-0063: An event bus in core-api, and workflow transitions that fire on events

**Status:** Proposed (2026-12-01). The open questions are in
[F19 §k](../requirements/phase-2/06-F19-event-bus-and-auto-transitions.md#k-open-questions).
**Date:** 2026-12-01
**Amends:** ADR-0062 decision 1 ("n8n holds the automation logic … this repo ships no rule
builder"): a workflow's own moves on events become native; n8n keeps everything that leaves
the system.
**Builds on:** ADR-0001 (code decides), ADR-0028 (workflows; moves only through the engine),
ADR-0033 (the notification outbox), ADR-0043 (settings are data, live at once), ADR-0051 (a
flag makes a branch live), ADR-0062 (the event catalog, hops)
**Keeps:** ADR-0058 / 0061 (triggers choose a ticket's workflow at handoff), ADR-0006 (a
runbook reaches a person), every out-of-reach rule of F18 §m
**Touches:** a new core-api app `apps/events`; every service that emits a notification event
today; `apps/lifecycle` (model, evaluator, `Trigger.EVENT`, routes); `apps/notifications`,
`apps/sla`, `apps/requester`, `apps/infra` (as subscribers); `thresholds.yaml`; the rollout
flags; admin-console's workflow canvas

## Context

A workflow is already a finite-state machine (ADR-0028). Only people, workflow actions and n8n
flows fire its transitions. The events that should drive it are already published (F18), but
only to n8n, and the reactions inside core-api are wired by hand:

- the lifecycle engine calls four hooks after every committed move;
- 23 services call `notifier.emit` or `ticket_events` directly, about 48 call sites.

So the simplest automation, "on a reply, resume the work", needs an n8n flow, a webhook round
trip and an automation account. And each new reaction to a change means editing the code that
made the change.

Four ways were weighed:

1. **Keep n8n for everything** (ADR-0062 as written). Simple to reason about, but every
   in-workflow move pays an external round trip, an account and a separate place to look. A
   flow can't take part in the change's guarantees.
2. **A message broker and services that consume each other's events** (Kafka, RabbitMQ).
   Real decoupling, but core-api is one deployable whose decisions rely on single-transaction
   guarantees (ADR-0001, BR-X-07), and the owner's machine has little memory to spare.
3. **Event sourcing.** Replays and history for free, but the whole data model changes and
   every rule in this repo is written against tables.
4. **An in-process bus with a transactional event log, and event-triggered transitions on the
   existing state machine.** It keeps one deployable and one transaction per change. It decouples
   publishers from reactions and gives workflows their missing input.

## Decision

1. **core-api gets an event bus** (`apps/events`).
   - A change (one business operation, committed in one transaction) publishes each named,
     versioned event it implies, once, through `EventBus.publish`; the publisher knows no
     subscriber.
   - The catalog stays F18's `NotificationEvent`.
   - Every publish writes a `domain_events` row in the change's transaction.
2. **Two kinds of subscriber.**
   - *In-transaction* subscribers each run in their own savepoint, and a failure is audited
     and never undoes the change. Today's hooks and the notification outbox become these.
   - *After-commit* subscribers run on Celery from the `domain_events` row once the change has
     committed: at least once, idempotent on (`event_id`, subscriber). No subscriber ever
     reacts to a rolled-back change.
3. **The first step changes no behaviour.** Every hook and emit call moves onto the bus, and the
   suite passes unchanged before anything new is built on it.
4. **Auto-transitions.**
   - A workflow admin marks a transition to fire on a ticket event, optionally under conditions
     over the event payload, drawn from a fixed catalog of paths and operators.
   - From one status, the first matching auto-transition in order fires, only while the ticket
     is still at that status and version.
   - Its move is `Trigger.EVENT`, governed like a person's: strict policy, transition rules,
     actions, the failed-transfer queue, audit.
5. **One chain counter.** An event published inside an event's reaction carries
   `depth = parent + 1`. Auto-transitions stop at `lifecycle.max_event_depth`, and F18's `hops`
   reads the same depth.
6. **Out of reach, whatever is drawn:**
   - moves out of triage, and out of or into a pipeline status;
   - a ticket security holds;
   - routing decisions, categories before handoff, review decisions.

   A refused auto-transition leaves the ticket where it is and writes an internal note for a
   person.
7. **The line with n8n.** A move within the ticket's own workflow, on an event, is an
   auto-transition. Anything that calls another system, waits on a person outside the
   workflow, or spans several tools is an n8n flow (ADR-0062).
8. **A rollout flag, `event_transitions`,** starting on (ADR-0051), lets a manager stop every
   auto-transition at once.

## Consequences

- Adding a reaction to a change means subscribing to its event, not editing the code that made
  the change. The four engine hooks and the emit call sites become publishes.
- A move's side effects are no longer readable in one function. The `domain_events` row, its
  `cause` and the audit context are where to trace them. `load-bearing.md` must record the
  subscriber savepoints, the after-commit dispatch, the stale check and the depth limit.
- Workflows get the statechart shape "state × event [guard] → transition / actions" without a
  new engine. The existing rules and actions are the guards and effects.
- In-workflow automations move from n8n to the diagram. The waiting-ladder flow's resume lane
  becomes an auto-transition.
- The `domain_events` table grows with every change. It is purged after
  `events.retention_days`.
- A broker can still be added later behind `EventBus` if core-api is ever split. Nothing in
  this decision prevents it, and nothing here needs it.
