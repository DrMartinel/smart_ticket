# ADR-0063: An event bus in core-api, and event-driven workflow rules

**Status:** Accepted (2026-12-01). The owner decided every question in
[F19 §k](../requirements/phase-2/06-F19-event-bus-and-auto-transitions.md#k-open-questions-decided),
retired F18's external n8n layer, and unified workflow automation into n8n-style event rules
(`When [Event] + [optional Status] + [Conditions] → [Actions]`) with no artificial workflow gates
or loop caps.
**Date:** 2026-12-01
**Supersedes:** [ADR-0062](0062-n8n-is-the-automation-engine.md) (keeps F18's widened event catalog
and moves business-time idle timers into `apps/lifecycle`; retires n8n, `apps/automation`
principals/tokens/gate, `Trigger.AUTOMATION`, and the `automation` rollout flag).
**Builds on:** ADR-0001 (code decides), ADR-0028 (workflows; moves only through the engine),
ADR-0033 (the notification outbox), ADR-0043 (settings are data, live at once)
**Keeps:** ADR-0058 / 0061 (triggers choose a ticket's workflow at handoff), ADR-0006 (a
runbook reaches a person)
**Touches:** a new core-api app `apps/events`; every service that emits a notification event
today; `apps/lifecycle` (`WorkflowEventRule`, `WorkflowEventRuleRun`, `IdleTimer` with `repeat`,
`add_comment` / `set_priority` actions, `CallWebhook` custom headers, `event.*` placeholders,
`Trigger.EVENT`, routes); `apps/notifications`, `apps/sla`, `apps/requester`, `apps/infra` (as
subscribers); `thresholds.yaml` (`events:`, `lifecycle.idle_sweep_minutes`); admin-console's
workflow editor; removes `apps/automation`, `infra/n8n/`, and compose's `automation` profile

## Context

A workflow is already a finite-state machine with a pluggable action catalog (ADR-0028), and
core-api already defines a rich catalog of domain events (`NotificationEvent`). Previously:

- the lifecycle engine called four hooks directly after every committed move;
- 23 services called `notifier.emit` or `ticket_events` directly (~48 call sites);
- reacting to an event (a reply, an idle timer, an SLA breach, a low rating) required an external
  n8n container, webhook round trips, automation principals, tokens, and a separate editor.

Four ways were weighed:

1. **Keep n8n as a separate external engine** (ADR-0062). Adds a separate container, database,
   editor, token/gate layer, and webhook round trip even for purely internal ticket automation.
2. **A message broker** (Kafka, RabbitMQ). Unnecessary for a single-deployable core-api whose
   guarantees rely on single-transaction commits (ADR-0001, BR-X-07).
3. **Event sourcing.** Rewrites the data model against tables every rule already relies on.
4. **An in-process event bus with a transactional event log, and n8n-style event rules directly
   inside `admin/workflows`.** Keeps one deployable, one transaction per change, one editor, and
   reuses the existing `WorkflowAction` engine (`MoveStatus`, `AddComment`, `SetPriority`,
   `SetField`, `AssignUser`, `AssignTeam`, `SetSla`, `ChangeWorkflow`, `SendEmail`,
   `CallWebhook`).

## Decision

1. **core-api gets an event bus** (`apps/events`).
   - A change (one business operation, committed in one transaction) publishes each named,
     versioned event it implies, once, through `EventBus.publish`; the publisher knows no
     subscriber.
   - The catalog stays `NotificationEvent`.
   - Every publish writes a `domain_events` row in the change's transaction.
2. **Two kinds of subscriber.**
   - *In-transaction* subscribers each run in their own savepoint; a failure is audited and never
     undoes the change. Today's lifecycle hooks and the notification outbox become these.
   - *After-commit* subscribers run on Celery from the `domain_events` row once the change has
     committed: at least once, idempotent on (`event_rule`, `event_id`). Nothing reacts to a
     rolled-back change.
3. **Unified n8n-style `WorkflowEventRule` (replaces transition-only auto-transitions).**
   - A workflow admin defines event rules in `admin/workflows`:
     **`When [Event]`** + **`at [Status | any non-triage status]`** + **`if [Conditions]`** →
     **`Run [WorkflowActions]`** (ordered, reusing `WorkflowAction` and `ActionRunner`).
   - Moving a ticket is simply using the `move_status` action (`Trigger.EVENT`, governed like a
     person's move); in-place automations (3-day reminder comment, SLA breach priority bump,
     low-rating follow-up note, outbound Slack webhook) run without needing dummy statuses.
   - Multiple matching rules on the same event all execute in `(order, created_at, id)` order.
   - Conditions are structured `(path, op, value)` clauses over a fixed catalog (`ticket.*`,
     `data.*`, `field.<name>`). Action templates also support `{{event.<key>}}` placeholders.
4. **n8n flexibility — no artificial workflow gates or loop caps.**
   - No rollout flag (each rule has `is_active`, like workflow actions), no `ticket_version` lock,
     and no security-hold gate on native workflow rules.
   - **No fixed depth cap or cycle blocker on event rules:** conditional and looping chains are
     allowed freely, matching n8n's philosophy. `domain_events.depth` and `cause` are still
     recorded for audit tracing, while loop termination, delays/timers, and deactivation
     (`is_active = false`) stay in the workflow author's hands.
5. **Existing engine boundaries remain intact:**
   - no transition into a pipeline status (already enforced by the lifecycle engine), and no
     event rule fires on or targets triage (`new`);
   - routing decisions, categories before handoff, and review decisions remain untouched because
     event rules only run governed workflow actions.
   - If a rule's action fails (e.g. a `move_status` refused by a transition rule), the run is
     recorded `failed` and an internal system note explains why (degrade toward humans).
6. **Native internal actions, repeating idle timers, and generic outbound webhooks.**
   - `add_comment` (internal note or public reply, tagged so system notes do not re-trigger
     event rules) and `set_priority` join `apps/lifecycle`'s action catalog; `call_webhook` gains
     optional JSON `headers` for external APIs.
   - Business-time idle timers (`ticket.idle`) live in `apps/lifecycle` with an optional `repeat`
     flag so periodic checks can fire every N business minutes while a ticket stays in a status.
   - F18's external n8n container, `apps/automation` principals/tokens/write gate,
     `Trigger.AUTOMATION`, and the `automation` rollout flag are retired.

## Consequences

- All workflow automation lives in one place (`admin/workflows`) with zero external automation
  containers, tokens, or webhook round trips.
- Adding a reaction to a change means subscribing to its event (in code for internal subsystems,
  or via a `WorkflowEventRule` in the UI for admins), never editing publishers.
- A move's side effects are traced via `domain_events` (`cause`, `depth`), `lifecycle_event_rule_runs`,
  `lifecycle_action_runs`, and `audit_log`.
- Because looping event chains are permitted freely (n8n philosophy), workflow authors are
  responsible for exit conditions, timer intervals, and toggling `is_active = false` if a rule
  misbehaves; Celery's task timeout bounds individual action execution.
- `domain_events` grows with every change and is purged daily after `events.retention_days`.
