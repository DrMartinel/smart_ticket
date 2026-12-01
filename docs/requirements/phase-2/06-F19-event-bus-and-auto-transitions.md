# 6. F19 Event bus and event-driven workflow rules — NEW + CHANGED

Should · Wave 9 · implements
[ADR-0063](../../adr/0063-an-event-bus-and-auto-transitions.md) (Accepted) ·
builds on [ADR-0028](../../adr/0028-configurable-ticket-lifecycle.md) (workflows as state
machines and action catalog), [ADR-0033](../../adr/0033-notifications-through-an-outbox.md)
(the notification outbox) · supersedes [F18](06-F18-automation.md) /
[ADR-0062](../../adr/0062-n8n-is-the-automation-engine.md) (keeps the widened event catalog and
moves business-time idle timers into `apps/lifecycle`; retires n8n and `apps/automation`).

**Status:** Accepted, 2026-12-01. All questions in §k are decided. Workflow automation uses a
single unified n8n-style `WorkflowEventRule` mechanism (`When [Event] + [optional Status] +
[Conditions] → Run [WorkflowActions]`) with no extra gates or fixed loop caps.

## a. Problem & goal

A workflow already has statuses, governed transitions, rules, and a pluggable action catalog
(`MoveStatus`, `SetField`, `AssignUser`, `AssignTeam`, `SetSla`, `ChangeWorkflow`, `SendEmail`,
`CallWebhook`, plus `AddComment` and `SetPriority`). What was missing was an internal event bus
and a way for workflows to react directly to domain events (`ticket.requester_replied`,
`ticket.idle`, `sla.breached`, `ticket.assigned`, `ticket.rated_low`, `incident.ticket_linked`)
without an external n8n server:

- "When a ticket sits in *Waiting on requester* for 3 business days, post a public reminder
  comment (staying in *Waiting on requester*), and at 7 business days fill *Resolution* and move
  to *Resolved*."
- "When the requester replies while we wait on them, move back to *In progress*."
- "When SLA breaches in any active status, raise priority to P1, add an internal note, and post
  to a Slack webhook."
- "Every 15 business minutes while *Verifying*, call a check webhook."

The code reacting to changes was also wired by hand (`engine.py` called four hooks directly, and
23 services called `notifier.emit` / `ticket_events` directly).

**Goal:**

1. **An event bus in core-api (`apps/events`).** Every business change publishes each event it
   implies once inside its transaction (`BR-F19-01`). Internal hooks and the notification outbox
   become savepoint-isolated in-transaction subscribers; workflow event rules run after commit.
2. **Unified n8n-style `WorkflowEventRule` in `admin/workflows`.** A workflow admin defines
   `When [Event] + [optional Status] + [Conditions] → [Actions]`, reusing the full
   `WorkflowAction` catalog (including `move_status`, `add_comment`, `set_priority`,
   `call_webhook` with custom headers, and `send_email`) plus one-shot or repeating business-time
   idle timers (`ticket.idle`).
3. **Retire F18's external n8n layer.** `infra/n8n/`, compose's `automation` profile,
   `apps/automation` (principals, tokens, write gate), `Trigger.AUTOMATION`, and the `automation`
   rollout flag are removed. Passive outbound F4 webhooks and `call_webhook` remain.

**Not goals:**

- A message broker (Kafka, RabbitMQ) or cross-service event bus.
- Event sourcing. Tables remain the source of truth; `domain_events` is an operational log.
- Event rules that override routing decisions, pre-handoff categories, triage (`new`), or human
  review decisions (ADR-0001).

## b. Process flow

```mermaid
flowchart LR
  C[A change commits] --> P[EventBus.publish]
  P --> L[(domain_events)]
  P --> S[In-txn subscribers<br/>SLA, notices, cues, outbox]
  L --> D[After-commit dispatch<br/>Celery]
  D --> R[WorkflowEventRules<br/>When Event + Status + Conditions]
  R --> A[ActionRunner<br/>MoveStatus, AddComment,<br/>SetPriority, CallWebhook, ...]
```

In-transaction subscribers run inside the change's transaction, each in its own savepoint. A
failure is audited and never undoes the change. After-commit subscribers run on Celery from the
`domain_events` row once committed, so nothing reacts to a rolled-back change.

## c. State changes

No new ticket states. A `move_status` action run by a `WorkflowEventRule` executes a governed
transfer with `Trigger.EVENT` (in `GOVERNED_TRIGGERS`). Events emitted inside a rule's actions
carry `depth = parent.depth + 1` and `cause = parent.event_id` for tracing. Rows:

| Row | Life |
|---|---|
| `domain_events` | written in the change's transaction; dispatched after commit; purged after `events.retention_days` |
| `lifecycle_event_rules` | active / inactive; workflow-scoped event rules (`status` nullable = any non-triage status) owning `WorkflowAction` rows |
| `lifecycle_event_rule_runs` | one per `(event_rule, event_id)` claimed before executing actions: `queued`, `succeeded`, `failed`, `stale` |
| `lifecycle_idle_timers` | active / inactive; one-shot (`repeat=false`) or repeating (`repeat=true`) business-time timers per workflow status |
| `lifecycle_idle_notices` | one per `(timer, ticket, transfer, occurrence)` so each timer occurrence fires once |

## d. Use cases

| Field | UC-F19-01 · 3-day reminder in place + 7-day auto-close + reply resume |
|---|---|
| Actor | The engine, on `ticket.idle` and `ticket.requester_replied` |
| Preconditions | Status `waiting_on_requester` has idle timers at 1440 and 3360 business minutes. Three active rules: (1) on `ticket.idle` (`data.business_minutes == 1440`) → `add_comment` (public reminder); (2) on `ticket.requester_replied` → `move_status(in_progress)`; (3) on `ticket.idle` (`data.business_minutes >= 3360`) → `set_field(resolution)` + `add_comment` (public) + `move_status(resolved)`. |
| Main flow | 1. At 3 business days, `idle_sweep` publishes `ticket.idle`. Rule 1 posts the public reminder while keeping the ticket in `waiting_on_requester`; notifications email the requester. 2. If the requester replies, `ticket.requester_replied` fires Rule 2 and moves the ticket to `in_progress` (`Trigger.EVENT`). 3. If still silent at 7 business days, Rule 3 sets `Resolution`, posts the closing note, and moves to `resolved`. |
| Exception | If `move_status` is refused by a transition rule or a `before` action fails, the rule run is marked `failed` and an internal system note explains why. |
| Rules | BR-F19-04..11 |

| Field | UC-F19-02 · SLA breach escalates in place and notifies Slack |
|---|---|
| Actor | The engine, on `sla.breached` |
| Preconditions | Workflow-wide rule (`status = null`) on `sla.breached` with condition `ticket.customer_tier in ["business", "enterprise"]` and actions `set_priority(P1)` + `add_comment(internal)` + `call_webhook(Slack URL, headers, body)`. |
| Main flow | When `sla.breached` commits for any non-triage status in the workflow, all three actions execute in order without changing the ticket's status. |
| Rules | BR-F19-05, 06, 08 |

| Field | UC-F19-03 · Repeating periodic check |
|---|---|
| Actor | The engine, on `ticket.idle` (`repeat = true`) |
| Preconditions | Status `verifying` has an `IdleTimer(business_minutes=15, repeat=true)`; rule on `ticket.idle` at `verifying` runs `call_webhook` to check health. |
| Main flow | Every 15 business minutes while the ticket stays in `verifying`, `idle_sweep` publishes a fresh `ticket.idle` (`occurrence = 1, 2, 3, ...`), and the rule runs the webhook check each time until the ticket leaves `verifying`. |
| Rules | BR-F19-07 |

| Field | UC-F19-04 · A workflow admin creates an event rule |
|---|---|
| Actor | Workflow admin (`workflows:manage`) |
| Main flow | 1. Opens **Admin › Workflows › [Workflow] › Event rules**. 2. Picks name, event, optional status (any status or specific non-triage status), conditions, ordered actions, reason. 3. Saves; live immediately. Rules containing `move_status` also show a bolt on the matching diagram edge. |
| Exception | 2x. Status is triage (`new`): 422 `event_rule_triage_status`. 2y. Event carries no ticket: 422 `event_rule_event_has_no_ticket`. 2z. Invalid condition or action params: 422 `event_rule_condition_invalid` / `event_rule_actions_invalid`. |
| Rules | BR-F19-08, 10 |

## e. Business rules

| ID | Rule |
|---|---|
| BR-F19-01 | A change is one business operation committed in one transaction. Each event it implies is published once through `event_bus.publish` inside that transaction, committing or rolling back with the change, with a deterministic `event_id` where it has one today |
| BR-F19-02 | An in-transaction subscriber runs in its own savepoint; its failure is audited (`event_subscriber_failed`) and never undoes the change or stops the next subscriber (BR-X-07) |
| BR-F19-03 | After-commit subscribers run only for committed events, at least once; each `WorkflowEventRuleRun` is claimed atomically on (`event_rule`, `event_id`) before running actions so duplicate deliveries never double-execute |
| BR-F19-04 | A rule pinned to a specific `status` fires only while the ticket is at that status; a workflow-wide rule (`status = null`) fires for any non-triage status in that workflow. No `ticket_version` lock |
| BR-F19-05 | A condition is a list of `(path, op, value)` clauses, all of which must hold, over `ticket.*`, `data.*`, and `field.<name>` from a fixed catalog |
| BR-F19-06 | Every action runs through `ActionRunner` (`Phase.EVENT`). A `move_status` action from an event rule uses `Trigger.EVENT` (governed like a person's move: strict policy, transition rules, actions, failed-transfer queue) |
| BR-F19-07 | Following n8n's philosophy, event rules impose no fixed depth cap or cycle blocker—looping chains and repeating timers are allowed freely; `depth` and `cause` are recorded on `domain_events` for traceability, while exit conditions, timer intervals, and `is_active` control live with the workflow author |
| BR-F19-08 | Existing lifecycle boundaries remain intact: transitions into pipeline statuses are forbidden, no event rule fires while a ticket is in triage (`new`) or can be pinned to `new`, and routing / pre-handoff categories / review decisions stay untouched. Handoff pipeline statuses (`auto_routed`, `escalated`, `pending_review`, `reopened`) may be matched freely, and no extra rollout flag or security-hold gate wraps workflows |
| BR-F19-09 | When any action in an event rule fails (e.g. a `move_status` refused by a transition rule or failed `before` action), the rule run is marked `failed`, `event_rule_failed` is audited, and an internal system note explains why (degrade toward humans); system notes never re-trigger event rules |
| BR-F19-10 | Creating, changing, toggling and deleting an event rule or idle timer takes a reason and writes an audit row; changes are live at once (ADR-0043) |
| BR-F19-11 | All active rules matching `(workflow, event, status, conditions)` execute in `(order, created_at, id)` order |

## f. Functional requirements

| ID | Requirement |
|---|---|
| FR-F19-001 | `apps/events`: `Event`, `EventBus.publish`, `subscribe(name or "*", handler, phase)`; catalog stays `NotificationEvent` |
| FR-F19-002 | `domain_events` row per publish in the change's transaction; after commit, `events.dispatch(event_id)` runs after-commit subscribers |
| FR-F19-003 | Lifecycle status hooks, `TicketEvents`, and `notifier.emit` run on `EventBus`; notifications, SLA clocks, requester notices and cues are `IN_TXN` subscribers |
| FR-F19-004 | `lifecycle_event_rules`: workflow, status (nullable), name, event, conditions (JSON), order, `is_active`, `changed_by`, `change_reason`; owns `WorkflowAction` rows (`event_rule` FK) |
| FR-F19-005 | Event rule dispatcher subscribes (`AFTER_COMMIT`) to every ticket event, claims `WorkflowEventRuleRun` atomically, and runs ordered `ActionRun` rows via `ActionRunner` (supporting `{{event.*}}` placeholders) |
| FR-F19-006 | Native actions `add_comment`, `set_priority`, `call_webhook` (with optional JSON `headers`), and `lifecycle_idle_timers` (with `repeat` flag) |
| FR-F19-007 | Routes under `/api/lifecycle/workflows/{id}/event-rules`, `/api/lifecycle/event-rules/{id}`, `/api/lifecycle/event-rules/conditions`, `/api/lifecycle/workflows/{id}/event-rule-runs`, and `/api/lifecycle/workflows/{id}/idle-timers` (`workflows:read` / `workflows:manage`, `agent=NONE`) |
| FR-F19-008 | Admin › Workflows UI: **Event rules** tab (create/edit/delete rules with event, optional status, typed conditions, ordered actions), **Idle timers** tab (with repeat toggle), **Runs** tab (failures first), and `⚡` badges on diagram edges targeted by a rule's `move_status` |
| FR-F19-009 | `events.purge` (beat, daily) deletes `domain_events` older than `events.retention_days` |

## g. Data changes

- `domain_events`: `id`, `name`, `version`, `ticket` (null), `data` (JSON, masked), `depth` (0),
  `cause` (null), `actor_type`, `actor_id`, `occurred_at`, `dispatched_at` (null).
- `lifecycle_event_rules`: `id`, `workflow`, `status` (null), `name`, `event`, `conditions`
  (JSON), `order` (0), `is_active` (true), `changed_by`, `change_reason`, timestamps.
- `lifecycle_workflow_actions`: adds nullable `event_rule` FK (4th owner in
  `chk_workflow_action_one_owner`).
- `lifecycle_event_rule_runs`: `id`, `event_rule`, `event_id` (plain UUID), `ticket`, `outcome`,
  `detail` (JSON), `created_at`; unique `(event_rule, event_id)`.
- `lifecycle_action_runs`: adds nullable `event_rule_run` FK, `event_data` (JSON), `event_cause`
  (UUID).
- `lifecycle_idle_timers`: `id`, `workflow`, `status_key`, `business_minutes`, `repeat` (false),
  `is_active` (true), `changed_by`, `change_reason`, timestamps.
- `lifecycle_idle_notices`: `id`, `timer`, `ticket`, `transfer`, `occurrence` (1), `created_at`;
  unique `(timer, ticket, transfer, occurrence)`.

Thresholds: `events.retention_days` (90), `events.dispatch_attempts` (5),
`lifecycle.idle_sweep_minutes` (5). No rollout flag.

## h. API changes, tasks, events

### h.1 Routes

| Route | Permission | Agent |
|---|---|---|
| `GET /api/lifecycle/event-rules/conditions` | `workflows:read` | NONE |
| `GET /api/lifecycle/workflows/{id}/event-rules` | `workflows:read` | NONE |
| `POST /api/lifecycle/workflows/{id}/event-rules` | `workflows:manage` | NONE |
| `PATCH/DELETE /api/lifecycle/event-rules/{id}` | `workflows:manage` | NONE |
| `GET /api/lifecycle/workflows/{id}/event-rule-runs` | `workflows:read` | NONE |
| `GET/POST /api/lifecycle/workflows/{id}/idle-timers` | `workflows:read` / `workflows:manage` | NONE |
| `PATCH/DELETE /api/lifecycle/idle-timers/{id}` | `workflows:manage` | NONE |

### h.2 Refusal codes

`event_rule_triage_status`, `event_rule_event_has_no_ticket`, `event_rule_condition_invalid`,
`event_rule_status_unknown`, `event_rule_actions_invalid`, `event_rule_not_found`,
`reason_required`.

### h.3 Celery

`events.dispatch(event_id)` (after commit), `events.purge` (beat, daily),
`lifecycle.idle_sweep` (beat, every `lifecycle.idle_sweep_minutes`), and
`lifecycle.run_event_actions` (sequential action execution with backoff retry).

## i. Impact on existing behaviour and regression tests

- Step 1 keeps the full core-api suite passing unchanged (savepoint isolation moves to `EventBus`).
- `Incidents.close_all` stays as is (`incident.resolved` carries no ticket).
- F18's `apps/automation`, `infra/n8n/`, `Trigger.AUTOMATION`, `AutomationTier`, and the
  `automation` rollout flag are retired cleanly.
- Leans on BR-X-02, BR-X-03, BR-X-07, BR-X-08.

## j. Acceptance criteria

```gherkin
Scenario: AC-F19-01 event bus preserves existing behaviour
  Given EventBus replaces the engine's hooks and wraps notifier.emit
  Then the full core-api suite passes unchanged

Scenario: AC-F19-02 3-day reminder in place + reply resume
  Given an idle timer of 1440 business minutes on waiting_on_requester
  And a rule on ticket.idle (business_minutes == 1440) that runs add_comment (public)
  And a rule on ticket.requester_replied that runs move_status(in_progress)
  When the ticket sits idle 1440 business minutes
  Then a public reminder comment is posted and the ticket stays in waiting_on_requester
  When the requester replies
  Then the ticket moves to in_progress with trigger "event"

Scenario: AC-F19-03 a refused move reaches a person
  Given a rule running move_status(resolved) where Resolution is required
  When its event fires and Resolution is empty
  Then the ticket stays, the rule run is "failed", and an internal note names the rule and refusal

Scenario: AC-F19-04 repeating idle timer fires periodically
  Given an idle timer of 15 business minutes with repeat=true on verifying
  When 30 business minutes elapse while the ticket stays in verifying
  Then ticket.idle fires for occurrence 1 and occurrence 2

Scenario: AC-F19-05 looping event rules are not blocked by a fixed depth cap
  Given conditional event rules that loop back across more than 5 chained events
  Then the loop runs until its exit condition stops it

Scenario: AC-F19-06 triage boundary
  Then no event rule can be pinned to triage (new)
  And no event rule fires while a ticket is in triage (new)

Scenario: AC-F19-07 a rolled-back change fires nothing
  When the change that published an event rolls back
  Then no after-commit subscriber runs for it
```

## k. Open questions (decided)

| ID | Question | Decision (owner, 2026-12-01) |
|---|---|---|
| OQ-F19-01 | Event rules in-transaction or after commit? | After commit: nothing reacts to a rolled-back change and slow actions never hold row locks |
| OQ-F19-02 | Multiple rules match the same event? | All matching rules execute in `(order, created_at, id)` order (n8n philosophy) |
| OQ-F19-03 | Condition language? | Structured `(path, op, value)` clauses over a fixed catalog, no arbitrary expressions |
| OQ-F19-04 | Fixed depth cap or cycle blocker on event rules? | Neither — copy n8n's philosophy: allow conditional and looping chains freely; `depth`/`cause` are logged for tracing only |
| OQ-F19-05 | External n8n engine vs. native rules? | Retire F18's external n8n layer (`ADR-0062` superseded); keep everything native in `admin/workflows` with `WorkflowEventRule` + `CallWebhook` (custom headers) + `SendEmail` |
| OQ-F19-06 | Fan out `incident.resolved` to linked tickets? | Not in F19; `Incidents.close_all` keeps that job |
| OQ-F19-07 | Actor of an event rule's actions/moves? | `None` (`actor_type=system`), with the rule and event recorded on runs and audit rows |
| OQ-F19-08 | `events.retention_days`? | 90 (and `event_rule_runs.event_id` is a plain UUID so purging `domain_events` preserves run history) |
| OQ-F19-09 | Failed event rule action: internal note or failed-transfer queue? | Both: internal system note on the ticket (which does not re-trigger rules); failed-transfer queue if a `move_status` `before` action fails |
| OQ-F19-10 | Rollout flag / extra gates on workflows? | None — no rollout flag, no `ticket_version` lock, no security-hold gate; each rule has `is_active` |

## l. Cross-feature rules this feature leans on

BR-X-01, BR-X-02, BR-X-03, BR-X-07, BR-X-08.

## m. Out of reach

A message broker or cross-service events; event sourcing; changing a routing decision, a
category before handoff or a review decision; moving a ticket out of triage (`new`) or into a
pipeline status.

## n. Build order

1. `apps/events`: `Event`, `EventBus`, `domain_events`, after-commit dispatch; hooks and
   `notifier.emit` moved onto it.
2. `apps/lifecycle`: unified `WorkflowEventRule` + `WorkflowEventRuleRun` (owning
   `WorkflowAction`), repeating `IdleTimer`, `add_comment` / `set_priority` / `call_webhook`
   headers, `{{event.*}}` placeholders, routes; retire F18's `apps/automation` and `infra/n8n/`.
3. `admin/workflows` UI: **Event rules**, **Idle timers** (with repeat), **Runs**, and canvas
   `⚡` edge indicators.
