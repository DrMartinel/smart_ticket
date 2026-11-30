# 6. F19 Event bus and auto-transitions: workflows that react to events — NEW + CHANGED

Should · Wave 9 · proposes
[ADR-0063](../../adr/0063-an-event-bus-and-auto-transitions.md) (Proposed) ·
builds on [ADR-0028](../../adr/0028-configurable-ticket-lifecycle.md) (workflows as state
machines), [F18](06-F18-automation.md) / [ADR-0062](../../adr/0062-n8n-is-the-automation-engine.md)
(the event catalog, the outbox, the hop limit), [ADR-0033](../../adr/0033-notifications-through-an-outbox.md)
(the notification outbox) · amends ADR-0062 decision 1.

**Status:** Draft, 2026-12-01, for the owner's review. Nothing in §k is decided yet. Paths and
call sites were checked against `main` @ `a6e50884`.

## a. Problem & goal

A workflow is already a finite-state machine: statuses are its states, transitions its edges,
transition rules its guards, and status and transition actions its side effects (ADR-0028). What
fires a transition today is only a person, a workflow action, or an n8n flow calling the move
route (F18). The events that should drive it (a reply, an SLA breach, an idle timer, an incident
link) are already fired. But nothing inside core-api can turn "in this status, on this event,
under this condition" into a move:

- "When the requester replies while we wait on them, go back to *In progress*." Today this is an
  n8n flow, a webhook round trip and an automation account.
- "When a ticket has sat in *Waiting on vendor* for 5 business days, go to *Escalated to vendor
  manager*." Today only n8n can do this.
- "When the incident a ticket belongs to resolves, move it to *Resolved*." Close-all does this,
  but it is hard-coded in `Incidents.close_all`.

The code that reacts to a change is also wired by hand. The lifecycle engine calls
`sla_clocks`, `ticket_notices`, `ticket_events` and `cues` directly after every committed move
(`engine.py`, two places). And 23 services call `notifier.emit` or a `ticket_events` method
themselves, about 48 call sites in all. A new reaction means editing the code that made the
change.

**Goal:**

1. **An event bus in core-api.** A change publishes each named, versioned event it implies, once (BR-F19-01). Every reaction
   subscribes to it, and the publisher no longer knows who reacts. Behaviour is unchanged: this
   step rewires and decides nothing new.
2. **Auto-transitions.** A workflow admin marks a transition to fire on an event, optionally
   under a condition. The engine takes it with the same rules, actions, policy and audit as a
   person's move: an event-driven state machine.
3. **n8n keeps what leaves the system.** Paging, vendor APIs, approvals, multi-step logic across
   tools. ADR-0063 draws the line.

**Not goals:**

- A message broker (Kafka, RabbitMQ) or services consuming each other's events. core-api stays
  one deployable (§m).
- Event sourcing. Tables stay the state; the event log is a log.
- Auto-transitions that change a routing decision, a category before handoff, a review
  decision, or anything `router.py` owns (ADR-0001).
- New action kinds. An auto-transition runs the transition's existing actions.

**Benchmark** ([benchmark.md](benchmark.md)):

- *Adopt:* statecharts' "state × event [guard] → transition / action" (Harel). Jira's automatic
  transitions on events and Zendesk's triggers.
- *Adapt:* the guard is the transition's existing rules plus a payload condition. The automatic
  move is a governed transfer, never a status write.
- *Skip:* ServiceNow's flows that write records directly. Every change here goes through the
  engine.

## b. Process flow

```mermaid
flowchart LR
  C[A change commits] --> P[publish event]
  P --> L[(domain_events)]
  P --> S[In-txn subscribers]
  L --> D[After-commit dispatch]
  D --> A[Auto-transitions]
  D --> O[Webhooks to n8n]
```

```mermaid
flowchart TB
  E[Event on ticket] --> M{Status has an\nauto-transition\non this event?}
  M -- no --> X[Nothing]
  M -- yes --> G{Condition holds\nand ticket still\nat that status?}
  G -- no --> X
  G -- yes --> T[Governed move\nTrigger.EVENT]
  T -- refused --> N[Audit + note\nfor staff]
  T -- done --> E2[ticket.moved\ndepth + 1]
```

In-transaction subscribers are today's hooks and the notification outbox. They run inside the
change's transaction, each in its own savepoint. A failure is audited and never reaches the
change. After-commit subscribers, auto-transitions first, run on Celery from the
`domain_events` row once the change has committed, so nothing reacts to a rolled-back change.

## c. State changes

No new ticket states. A move an auto-transition makes is a transfer with trigger `event` (a new
`Trigger` value, in `GOVERNED_TRIGGERS`). An event published inside a move carries
`depth = parent.depth + 1`. Rows:

| Row | Life |
|---|---|
| `domain_events` | written in the change's transaction; dispatched after commit; purged after `events.retention_days` |
| `lifecycle_auto_transitions` | active / inactive; data a workflow admin edits with a reason |
| `lifecycle_auto_transition_runs` | one per (auto-transition, event) evaluated and matched: `moved`, `refused`, `stale`, `skipped_depth`, `skipped_hold` |

## d. Use cases

| Field | UC-F19-01 · A reply resumes the work |
|---|---|
| Actor | The engine, on `ticket.requester_replied` |
| Preconditions | Workflow *IT Support – standard*: transition `waiting_on_requester → in_progress` has an auto-transition on `ticket.requester_replied`, active |
| Main flow | 1. The requester's reply commits and publishes `ticket.requester_replied`. 2. After commit, the dispatcher finds the auto-transitions from the ticket's current status naming that event. 3. The condition holds (none here), the ticket is still at `waiting_on_requester` at the event's version, and the chain depth is under the limit. 4. The engine requests the move with `Trigger.EVENT`: rules, `before` actions and policy apply. 5. The move commits and publishes `ticket.moved` with depth 1. |
| Alternate | 3a. The ticket has moved since the event: run `stale`, nothing else. |
| Exception | 4x. A rule refuses (a required field) or a `before` action aborts: run `refused`; an internal system note names the auto-transition and the refusal; the ticket stays. |
| Postconditions | Transfer with `trigger=event` and the run's id; audit row `auto_transition_fired` |
| Rules | BR-F19-04..09 |

| Field | UC-F19-02 · A timer escalates a stalled vendor wait |
|---|---|
| Actor | The engine, on `ticket.idle` (F18 idle timers) |
| Preconditions | An idle timer of 2400 business minutes on `waiting_on_vendor`; an auto-transition `waiting_on_vendor → vendor_escalated` on `ticket.idle` with condition `data.business_minutes ≥ 2400` |
| Main flow | As UC-F19-01, fired by the idle sweep's event. |
| Rules | BR-F19-05 |

| Field | UC-F19-03 · A workflow admin draws an auto-transition |
|---|---|
| Actor | Workflow admin (`workflows:manage`) |
| Main flow | 1. Opens a transition on the workflow's diagram. 2. *Fires on*: picks an event from the catalog's ticket events, adds conditions, a reason. 3. Saves; the diagram marks the edge. |
| Exception | 2x. The transition leaves a pipeline status (`new` and the rest; only the pipeline moves those) or enters one: 422 `auto_transition_pipeline_status`. 2y. The event carries no ticket (e.g. `incident.confirmed`): 422 `auto_transition_event_has_no_ticket`. 2z. An unknown path or operator in a condition: 422 `auto_transition_condition_invalid`. |
| Rules | BR-F19-10, 11 |

| Field | UC-F19-04 · Two auto-transitions would loop |
|---|---|
| Actor | The engine |
| Preconditions | A → B on `ticket.moved` and B → A on `ticket.moved` |
| Main flow | 1. A move publishes `ticket.moved` (depth 0) → B (depth 1) → A (depth 2) … 2. At `lifecycle.max_event_depth` the next match is not taken: run `skipped_depth`, audit `auto_transition_loop_stopped`, an internal note. |
| Rules | BR-F19-07 |

## e. Business rules

| ID | Rule |
|---|---|
| BR-F19-01 | A change is one business operation a service commits in one transaction: a move, an assignment, a comment, a priority or field write, an SLA or idle sweep's notice, an incident or security decision, an access grant. Each event a change implies (a move into `blocked` implies `ticket.moved` and `ticket.blocked`) is published exactly once through `events.publish`, inside that transaction, so it commits or rolls back with the change, with a deterministic `event_id` where it has one today. Reads and incidental writes (audit rows, a token's `last_used_at`, sessions) publish nothing |
| BR-F19-02 | An in-transaction subscriber runs in its own savepoint; its failure is audited (`event_subscriber_failed`) and never undoes the change or stops the next subscriber (BR-X-07) |
| BR-F19-03 | After-commit subscribers run only for committed events, at least once, idempotent on (`event_id`, subscriber) |
| BR-F19-04 | An auto-transition fires only when the ticket is still at the transition's `from_status` and at the event's `ticket_version`; otherwise its run is `stale` |
| BR-F19-05 | A condition is a list of (path, operator, value) clauses, all of which must hold, over the event payload (`ticket.*`, `data.*`, `field.<name>`); paths and operators come from a fixed catalog |
| BR-F19-06 | An auto-transition's move is `Trigger.EVENT`: governed like a person's (strict policy, transition rules, `before` / `after` / `enter` actions, the failed-transfer queue), never a status write (ADR-0028) |
| BR-F19-07 | An event published inside an auto-transition's move carries `depth = parent.depth + 1`; at `lifecycle.max_event_depth` no auto-transition fires. F18's `hops` reads the same depth |
| BR-F19-08 | No auto-transition fires on a ticket security holds, a ticket in triage (`new`), or out of or into a pipeline status; routing decisions, categories before handoff and review decisions are never an auto-transition's to change |
| BR-F19-09 | A refused auto-transition (rule, `before` action, policy) leaves the ticket where it is and writes an internal system note naming the auto-transition and the refusal, so a person sees it (degrade toward humans) |
| BR-F19-10 | Creating, changing, turning off and deleting an auto-transition takes a reason and writes an audit row; the change is live at once (ADR-0043) |
| BR-F19-11 | From one status, at most one auto-transition fires per event: the first in the status's `order` whose condition holds |
| BR-F19-12 | Auto-transitions act only while the `event_transitions` rollout flag is live (ADR-0051: starts on), checked per run |

## f. Functional requirements

| ID | Requirement |
|---|---|
| FR-F19-001 | `apps/events`: `Event` (name, version, ticket, data, `event_id`, depth, cause), `EventBus.publish`, `subscribe(name or "*", handler, phase)`; the catalog stays `NotificationEvent` (F4/F18), renamed nowhere |
| FR-F19-002 | `domain_events` row per publish, in the change's transaction; after commit, `events.dispatch(event_id)` runs the after-commit subscribers |
| FR-F19-003 | Step 1, no behaviour change: the engine's four status hooks, `TicketEvents` and every `notifier.emit` call site become publishes; notifications, SLA clocks, requester notices and cues become subscribers. The whole suite passes unchanged |
| FR-F19-004 | `lifecycle_auto_transitions`: transition, event name, conditions (JSON), `order`, `is_active`, `changed_by`, `change_reason` |
| FR-F19-005 | The dispatcher subscribes to every ticket event: for the ticket's current status, the active auto-transitions naming the event, in order; the first whose condition holds is taken (BR-F19-04..12) |
| FR-F19-006 | Routes under `/api/lifecycle/transitions/{id}/auto-transitions` (`workflows:manage`, agent tier NONE, automation tier NONE); a condition catalog route lists paths and operators |
| FR-F19-007 | Admin › Workflows canvas: a *Fires on* panel on a transition; an edge with an auto-transition shows a bolt and its event |
| FR-F19-008 | `lifecycle_auto_transition_runs` lists the last runs per workflow on the canvas, refusals first |
| FR-F19-009 | `events.purge` (beat, daily) deletes `domain_events` older than `events.retention_days` |

## g. Data changes

`domain_events`: `id` (= `event_id`), `name`, `version`, `ticket` (null), `ticket_version` (null),
`data` (JSON, masked only), `depth` (0), `cause` (parent `event_id`, null), `actor_type`,
`actor_id`, `occurred_at`, `dispatched_at` (null).

`lifecycle_auto_transitions`: `id`, `transition`, `event`, `conditions` (JSON list),
`order` (0), `is_active` (true), `changed_by`, `change_reason`, timestamps; unique (`transition`,
`event`, `conditions` hash).

`lifecycle_auto_transition_runs`: `id`, `auto_transition`, `event_id`, `ticket`, `outcome`,
`transfer` (null), `detail` (JSON), `created_at`; unique (`auto_transition`, `event_id`).

```json
{ "transition": "waiting_on_requester → in_progress",
  "event": "ticket.requester_replied",
  "conditions": [ { "path": "ticket.customer_tier", "op": "in", "value": ["business", "enterprise"] } ],
  "order": 0, "is_active": true, "change_reason": "Business customers resume at once" }
```

Thresholds: `lifecycle.max_event_depth` (proposed 3), `events.retention_days` (proposed 90). A
new rollout flag `event_transitions`.

## h. API changes, tasks, events

### h.1 Routes

| Route | Permission | Agent | Automation |
|---|---|---|---|
| `GET /api/lifecycle/transitions/{id}/auto-transitions` | `workflows:read` | NONE | NONE |
| `POST /api/lifecycle/transitions/{id}/auto-transitions` | `workflows:manage` | NONE | NONE |
| `PATCH/DELETE /api/lifecycle/auto-transitions/{id}` | `workflows:manage` | NONE | NONE |
| `GET /api/lifecycle/auto-transitions/conditions` | `workflows:read` | NONE | NONE |
| `GET /api/lifecycle/workflows/{id}/auto-transition-runs` | `workflows:read` | NONE | NONE |

### h.2 Refusal codes

`auto_transition_pipeline_status`, `auto_transition_event_has_no_ticket`,
`auto_transition_condition_invalid`, `auto_transition_not_found`, `reason_required`.

### h.3 Celery

`events.dispatch(event_id)` (after commit, default queue), `events.purge` (beat). The
dispatcher retries a run that hit a database error up to `events.dispatch_attempts`; after that,
an audited `auto_transition_failed` and a note.

### h.4 Payload

F18's webhook body reads `hops` from the event's `depth`; nothing else changes.

## i. Impact on existing behaviour and regression tests

- Step 1 is a refactor: the whole suite must pass with no test changed except those that assert
  how a hook is called. `test_a_database_failure_in_the_status_events_never_undoes_the_move`
  and the other savepoint tests move to the bus's subscriber savepoint.
- `Incidents.close_all` stays as it is; an auto-transition on `incident.resolved` cannot replace
  it, because that event carries no ticket (OQ-F19-06).
- The n8n waiting-ladder flow and an auto-transition on `ticket.requester_replied` would both
  move the ticket; the second finds it `stale`. The README says to use one or the other.
- Leans on BR-X-02, BR-X-03, BR-X-07, BR-X-08.

## j. Acceptance criteria

```gherkin
Scenario: AC-F19-01 step 1 changes nothing
  Given the bus replaces the engine's hooks and every notifier.emit call
  Then the full core-api suite passes unchanged

Scenario: AC-F19-02 a reply resumes the work
  Given an auto-transition waiting_on_requester → in_progress on ticket.requester_replied
  When the requester replies to a waiting ticket
  Then the ticket moves to in_progress with trigger "event"

Scenario: AC-F19-03 a refused auto-transition reaches a person
  Given the transition's rule requires the field Resolution
  When its event fires and the field is empty
  Then the ticket stays and an internal note names the auto-transition and the rule

Scenario: AC-F19-04 a stale event moves nothing
  When a person moves the ticket before the dispatcher runs
  Then the run is "stale" and the ticket stays where the person put it

Scenario: AC-F19-05 a loop stops at max_event_depth
  Given two auto-transitions that answer each other on ticket.moved
  Then at most max_event_depth moves happen and an audit row says the loop stopped

Scenario: AC-F19-06 out of reach
  Then no auto-transition can be drawn out of or into a pipeline status
  And none fires on a ticket security holds

Scenario: AC-F19-07 a rolled-back change fires nothing
  When the change that published an event rolls back
  Then no after-commit subscriber runs for it
```

## k. Open questions

| ID | Question | Proposal |
|---|---|---|
| OQ-F19-01 | Auto-transitions in the change's transaction, or after commit? | After commit: nothing reacts to a rolled-back change, and a slow rule never holds the row lock |
| OQ-F19-02 | Several auto-transitions match from one status? | The first in `order` (BR-F19-11); the canvas shows the order |
| OQ-F19-03 | The condition language? | Structured clauses over a fixed path and operator catalog, no expressions |
| OQ-F19-04 | `lifecycle.max_event_depth`? | 3 |
| OQ-F19-05 | Does F18's `hops` become the bus's `depth`? | Yes, one chain counter for moves and n8n writes |
| OQ-F19-06 | Should incident events fan out to their tickets, so `incident.resolved` can drive auto-transitions? | Not in F19; close-all keeps that job |
| OQ-F19-07 | Who is the actor of an auto-transition's move? | None (`actor_type=system`), with the auto-transition and event on the transfer and audit row |
| OQ-F19-08 | `events.retention_days`? | 90 |
| OQ-F19-09 | A refused auto-transition: an internal note, or the failed-transfer queue only? | Both: the note on the ticket; the queue for a `before` action that failed |
| OQ-F19-10 | A rollout flag of its own, or F18's `automation`? | Its own, `event_transitions`, starting on |

## l. Cross-feature rules this feature leans on

BR-X-01, BR-X-02, BR-X-03, BR-X-07, BR-X-08.

## m. Out of reach

A message broker or cross-service events; event sourcing; changing a routing decision, a
category before handoff or a review decision; moving a ticket out of triage or into or out of
a pipeline status; acting on a ticket security holds; new action kinds.

## n. Build order

1. `apps/events`: `Event`, `EventBus`, `domain_events`, after-commit dispatch; every publisher
   and hook moved onto it with no behaviour change (FR-F19-001..003).
2. Auto-transitions: model, condition catalog and evaluator (pure, in `lifecycle/domain`), the
   dispatcher subscriber, `Trigger.EVENT`, runs, routes, the flag, thresholds.
3. The canvas: *Fires on* panel, the bolt on edges, the runs list.
4. Docs: the n8n README's line between auto-transitions and flows; the waiting-ladder flow drops
   its resume lane in favour of an auto-transition.
