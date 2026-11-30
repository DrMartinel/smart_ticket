# 6. F18 Automation through n8n: events out, governed writes in — NEW

Should · Wave 8 · proposes
[ADR-0062](../../adr/0062-n8n-is-the-automation-engine.md) (Accepted) ·
builds on [F4](06-F4-notifications.md) (webhook subscriptions),
[ADR-0028](../../adr/0028-configurable-ticket-lifecycle.md) (workflows),
[ADR-0045](../../adr/0045-roles-are-permission-sets-with-scope.md) (permissions),
[ADR-0046](../../adr/0046-agent-acts-as-the-user.md) (tiers on routes).

**Status:** Accepted, 2026-11-30: the owner accepted every proposal in §k
the same day. Not built. Paths and routes were checked against `main` @
`8607b347`.

## a. Problem & goal

A workflow today is a place to move tickets. It can also run actions, but
only when a ticket changes status or a custom field, never on a condition,
never on a timer, and an external system can only answer a call the
lifecycle made. Admins cannot build:

- "When a gold customer's storage ticket is handed off, page the on-call
  engineer and set the field *Escalation path*."
- "If a ticket sits in *Waiting on requester* for 3 business days, remind
  the requester; after 7, resolve it with a note."
- "When an incident is confirmed, post to the status page, and when it
  resolves, close every linked ticket's vendor case."
- "When a P1 breaches its response SLA, reassign it to the team lead and
  open a bridge call."
- "When the requester replies on a ticket in *Waiting on vendor*, forward
  the reply to the vendor's API."

**Goal:** an admin builds any of these in **n8n**, without code in this
repo, while core-api keeps every decision it owns today:

- **Events out.** core-api publishes what happens to tickets, SLAs,
  conversations, incidents and security as signed, masked, versioned
  events (F4's webhook subscriptions, widened).
- **Writes in, governed.** n8n changes a ticket only by calling core-api
  routes as an **automation principal**: a non-person identity with granted
  permissions, an automation tier on every route, a kill switch and an
  audit row per write.
- **Workflows stay the state machine.** An automation's move goes through
  `lifecycle.move` like a person's: a strict workflow's transitions, rules
  and actions apply to it.

**Not goals:**

- A workflow canvas of our own for conditions and branches; n8n is that
  canvas (ADR-0062).
- Automations that choose or change a routing decision, a category before
  handoff, a review decision, or anything ADR-0001 keeps in `router.py`.
- Tickets opened by automation (ADR-0059: every ticket comes from the
  agent or a late reopen; see OQ-F18-06).
- Agent turns started by automation (F16 §m).

**Benchmark** ([benchmark.md](benchmark.md)):

- *Adopt:* Zendesk triggers (event → conditions → actions) and Jira
  Automation's rule audit log; ServiceNow Flow Designer's "integration
  user" with its own role.
- *Adapt:* the conditions and branches live in n8n, not in our UI; we keep
  only the event, the identity and the write path.
- *Skip:* Jira's "run as the rule's author". An automation never borrows a
  person's identity (BR-F18-03).

## b. Process flow

```mermaid
flowchart LR
  E[Ticket event] --> O[Event outbox]
  O --> S[Signed webhook]
  S --> N[n8n flow]
  N --> C[core-api route]
  C --> G{Automation gate}
  G -- allowed --> L[lifecycle / service]
  G -- refused --> R[4xx to n8n]
  L --> A[Audit row]
  L --> E
```

```mermaid
flowchart TB
  T[Timer sweep] --> I[ticket.idle event]
  I --> O[Event outbox]
```

An automation's write produces events like any other write. Each event
carries the chain it came from, and the gate refuses a write whose chain is
longer than `automation.max_hops` (BR-F18-08).

## c. State changes

No new ticket states. A move made by an automation is a transfer with
trigger `automation` (new value of `Trigger`), held to the workflow like
`manual` (`GOVERNED_TRIGGERS`). New rows:

| Row | Life |
|---|---|
| `automation_principals` | active → suspended → revoked; a revoked one never returns |
| `automation_tokens` | issued → rotated / revoked; one active per principal |
| `automation_events` | written with the change, delivered per subscription (F4 `Message`); step 2, with hops |
| `automation_idle_timers` | active / inactive; data, edited by a workflow admin |

## d. Use cases

| Field | UC-F18-01 · A flow reacts to a handoff |
|---|---|
| Actor | n8n (automation principal `n8n-ops`) |
| Trigger | `ticket.handed_off` delivered to a subscription |
| Preconditions | Subscription active; principal active with `tickets:fields:write`, `tickets:comment:staff`; `automation` flag live |
| Main flow | 1. core-api commits the handoff and the event row in one transaction. 2. The dispatcher POSTs the signed event. 3. n8n checks the signature, branches on `ticket.customer.tier` and `ticket.category`. 4. n8n calls `PUT /api/lifecycle/tickets/{id}/fields` with its token, `X-Automation-Event` and `Idempotency-Key`. 5. The gate checks token, tier, permission, flag and hops; the write runs and is audited `actor_type=automation`. |
| Alternate | 3a. No branch matches: n8n does nothing; core-api records only the delivery. |
| Exception | 4x. 403 `automation_tier_none` / `permission_denied`; 409 `stale_version`; 423 `automation_off`. n8n's error branch handles it; the ticket is unchanged. |
| Postconditions | Field set, one audit row naming principal, event and n8n execution |
| Rules | BR-F18-01..05, 08 |

| Field | UC-F18-02 · A ticket idles in a waiting status |
|---|---|
| Actor | Beat (`automation.idle_sweep`), then n8n |
| Trigger | A ticket has been in a status with an active idle timer for its business-time threshold |
| Preconditions | Timer `waiting_on_requester` / 3 business days on workflow *IT Support – standard* |
| Main flow | 1. The sweep finds the ticket, writes `ticket.idle` once per (ticket, timer, entry into the status). 2. n8n posts a public comment (masked by `comments.add`). 3. A second timer at 7 days fires; n8n moves the ticket to `resolved` through `POST …/move`, which a strict workflow must allow from `waiting_on_requester`. |
| Exception | 3x. The workflow has no such transition: 409 `transition_not_allowed`; the ticket stays; n8n's error branch notifies the team lead. |
| Rules | BR-F18-06, 07 |

| Field | UC-F18-03 · An admin connects n8n |
|---|---|
| Actor | Workflow admin with `automation:manage` |
| Main flow | 1. Admin → Automation → New principal, with a reason. 2. Grants permissions from the automation-grantable set only. 3. Issues a token (shown once). 4. Adds a subscription for chosen events to the n8n webhook URL, on an allowed host. 5. Sends a test event. |
| Exception | 2x. A permission outside the grantable set: 422 `permission_not_grantable`. |
| Rules | BR-F18-03, 04, 10 |

| Field | UC-F18-04 · Security stops all automation |
|---|---|
| Actor | Security or manager |
| Main flow | 1. Admin → Rollout → `automation` off (F9), or `POST /api/rollout/off`. 2. Every automation write gets 423 `automation_off` at once; events keep being recorded and delivered. |
| Rules | BR-F18-09 |

## e. Business rules

| ID | Rule |
|---|---|
| BR-F18-01 | Every event is written in the transaction of the change it describes, with an `event_id`, a schema `version` and `occurred_at`. Delivery is at least once; consumers dedupe on `event_id` |
| BR-F18-02 | An event carries masked fields only (BR-F4-06): masked subject and body, never a quarantined value, never a `proposed_*` field |
| BR-F18-03 | An automation acts only as an automation principal, never as a person. Its token is not a session (ADR-0029) and cannot sign in to a frontend |
| BR-F18-04 | A principal holds only permissions in the automation-grantable set (§h.3); access, rollout, thresholds, KB authority, PII reveal, security release, review decisions and runbook approval are never grantable |
| BR-F18-05 | Every route declares `automation=AutomationTier.…`; the default is `NONE`. A route without `WRITE` refuses an automation token even if the principal holds the permission |
| BR-F18-06 | An automation's move is `Trigger.AUTOMATION`, governed: a strict workflow's transitions, rules and `before` actions apply, and a refused move changes nothing |
| BR-F18-07 | A blocked ticket, or one with an open item in a security queue, refuses every automation write (`automation_security_hold`) |
| BR-F18-08 | A write names the event it reacts to (`X-Automation-Event`). Its own events carry `hops = parent.hops + 1`; a write whose parent is at `automation.max_hops` is refused (`automation_loop`) |
| BR-F18-09 | The `automation` rollout flag gates every automation write, checked per request (ADR-0051: starts on) |
| BR-F18-10 | Creating, suspending, revoking a principal, issuing or rotating a token, and changing its grants each take a reason and write an audit row |
| BR-F18-11 | An automation write with an `Idempotency-Key` seen in the last `automation.idempotency_window_hours` returns the first answer and changes nothing |
| BR-F18-12 | Automation never executes, approves or resolves a runbook: every runbook route is `NONE` (ADR-0006) |

## f. Functional requirements

| ID | Requirement |
|---|---|
| FR-F18-001 | The event catalog is F4's (`CATALOG` in `apps/notifications/domain/vocabulary.py`); an event only webhook subscribers get is `subscribers_only`, with no person cells. §h.1 is its first version. Built 2026-11-30 (step 1) |
| FR-F18-002 | `ticket.*` events carry a ticket snapshot: id, masked subject, status and status kind, workflow, category, priority, team, assignee, customer tier, latest branch and reason code, the resolution SLA due time (`sla_due_at`), custom field values, `updated_version` |
| FR-F18-003 | Delivery reuses F4's `WebhookSubscription` and dispatcher (signature header, retries, failed queue); subscriptions may name automation events |
| FR-F18-004 | `automation.idle_sweep` runs every `automation.idle_sweep_minutes` and emits `ticket.idle` once per timer per entry into the status |
| FR-F18-005 | `AutomationAuth` authenticates `Authorization: Automation <token>`, resolves the principal and its grants, and applies tier, flag, security hold and hop checks before the handler |
| FR-F18-006 | Admin → Automation: principals, grants, tokens, subscriptions, idle timers, the delivery log and the last 500 automation writes |
| FR-F18-007 | Compose gains an `n8n` service under the `automation` profile, its host in `OUTBOUND_ALLOWED_HOSTS`, with example flows in `infra/n8n/flows/` |
| FR-F18-008 | `GET /api/notifications/events` returns the catalog for subscribers and n8n authors (`notifications:webhooks:manage`). Built 2026-11-30 (step 1) |
| FR-F18-009 | Notification webhook payloads fill `priority` (today always `null`) |

## g. Data changes

`automation_principals`: `id`, `name` (unique), `description`, `state`,
`created_by`, `change_reason`, timestamps. Grants reuse F14's scoped grants
with a principal subject (OQ-F18-02).

`automation_tokens`: `id`, `principal`, `hash` (SHA-256 of the token),
`prefix` (first 8 chars, shown), `state`, `issued_by`, `issued_at`,
`last_used_at`, `revoked_at`.

`automation_events`: `id` (= `event_id`), `event`, `version`, `ticket`,
`payload` (JSON), `parent_event` (nullable), `hops`, `caused_by_principal`
(nullable), `occurred_at`.

`automation_idle_timers`: `id`, `workflow`, `status_key`,
`business_minutes`, `is_active`, `changed_by`, `change_reason`.

`audit_log.actor_type` gains `automation`; `actor_id` is the principal.

```json
{ "event": "ticket.idle", "version": 1, "event_id": "7f0c…", "hops": 0,
  "occurred_at": "2026-12-03T02:00:00Z",
  "timer": { "status": "waiting_on_requester", "business_minutes": 1440 },
  "ticket": { "id": "TKT-2026-000812", "status": "waiting_on_requester",
              "workflow": "IT Support – standard", "category": "storage",
              "priority": "P3", "team": "storage", "customer_tier": "gold",
              "updated_version": 14 } }
```

## h. API changes, tasks, events

### h.1 Events, version 1

Existing F4 events stay. Added (§k OQ-F18-01 asks which ship first):

| Group | Events |
|---|---|
| Ticket lifecycle | `ticket.moved` (every committed status change), `ticket.handed_off` (an auto-route, a review decision or a reopen, once the ticket is in its workflow and with a team; never for a blocked or escalated ticket, nor a HITL one until a reviewer decides), `ticket.workflow_changed`, `ticket.priority_changed` (a person's change), `ticket.field_changed`, `ticket.blocked`, `ticket.escalated`, existing `ticket.assigned` / `reassigned` / `unassigned` / `resolved` / `reopened` / `rated_low`. The existing `ticket.status_changed` fires only when a ticket starts waiting on its requester |
| Conversation | `ticket.internal_note` (a visible staff note), existing `ticket.public_comment` (support's reply) / `requester_replied` |
| Time and SLA | `ticket.idle`, existing `sla.warning` / `sla.breached` / `sla.breached_escalated` |
| Incidents and security | `incident.confirmed`, `incident.resolved`, `incident.ticket_linked`, `security.ticket_released`, existing `incident.proposed` / `security.alert` |

### h.2 New routes

| Route | Permission | Agent tier | Automation tier |
|---|---|---|---|
| `GET/POST /api/automation/principals` | `automation:manage` | NONE | NONE |
| `POST /api/automation/principals/{id}/tokens` | `automation:manage` | NONE | NONE |
| `POST /api/automation/principals/{id}/suspend` · `/revoke` | `automation:manage` | NONE | NONE |
| `GET/POST/PATCH /api/automation/idle-timers` | `workflows:manage` | NONE | NONE |
| `GET /api/notifications/events` (built, step 1) | `notifications:webhooks:manage` | NONE | READ |
| `GET /api/automation/writes` | `automation:manage` | NONE | NONE |

### h.3 Automation tiers on existing routes

| Route | Tier |
|---|---|
| `POST /api/lifecycle/tickets/{id}/move` | WRITE |
| `PUT /api/lifecycle/tickets/{id}/fields` | WRITE |
| `POST /api/tickets/{id}/comments` | WRITE |
| `POST /api/tickets/{id}/reassign` | WRITE |
| `POST /api/tickets/{id}/priority` | WRITE |
| `GET` ticket, thread, SLA, team and incident reads | READ |
| `GET /api/lifecycle/workflows/{id}` (a flow turns a status key into an id; `workflows:read` grantable) | READ |
| `POST /api/itsm/review-items/{id}/execute` and every runbook route | NONE |
| Everything else | NONE |

Grantable set: the permissions those routes require, nothing more.

### h.4 Refusal codes

`automation_tier_none`, `automation_off`, `automation_loop`,
`automation_security_hold`, `automation_token_revoked`,
`permission_not_grantable`, `idempotency_conflict`.

### h.5 Celery and thresholds

`automation.idle_sweep` (beat). `thresholds.yaml` gains `automation:`
`max_hops`, `idle_sweep_minutes`, `idempotency_window_hours`,
`max_writes_per_minute_per_principal`.

## i. Impact on existing behaviour and regression tests

- F4 webhook payloads change shape (a `version` field, `priority` filled):
  a subscriber reading `priority: null` sees values. Test the old keys stay.
- `Trigger.AUTOMATION` joins `GOVERNED_TRIGGERS`: test a strict workflow
  refuses an automation move it would refuse a person.
- The lifecycle's `trigger_n8n` action stays as is (a synchronous gate on a
  move); its callback output stays unused (OQ-F18-09).
- `test_access_equivalence.py` gains every route's automation tier; a route
  without one fails.
- Leans on BR-X-02 (auth on every route), BR-X-03 (audit), BR-X-06
  (masking), BR-X-07 (failures never touch routing).

## j. Acceptance criteria

```gherkin
Scenario: AC-F18-01 an automation sets a field after a handoff
  Given principal "n8n-ops" holds tickets:fields:write
  And a subscription to ticket.handed_off
  When a ticket is handed off and n8n calls PUT /fields with its token
  Then the field is set and one audit row names "n8n-ops" and the event

Scenario: AC-F18-02 a strict workflow refuses an automation's move
  Given a strict workflow with no transition from waiting_on_requester to resolved
  When n8n moves a ticket there
  Then the answer is 409 transition_not_allowed and the ticket is unchanged

Scenario: AC-F18-03 a blocked ticket is out of automation's reach
  When n8n comments on a blocked ticket
  Then the answer is 423 automation_security_hold

Scenario: AC-F18-04 a loop stops at max_hops
  Given two flows that each react to the other's change
  Then the write at max_hops + 1 is refused with automation_loop

Scenario: AC-F18-05 the kill switch
  When the automation flag is turned off
  Then every automation write is refused with automation_off
  And events are still delivered

Scenario: AC-F18-06 an idle timer fires once per stay
  Given a 3-business-day timer on waiting_on_requester
  When a ticket stays 4 business days
  Then exactly one ticket.idle is written for that stay

Scenario: AC-F18-07 a permission outside the grantable set
  When an admin grants pii:reveal to a principal
  Then the answer is 422 permission_not_grantable
```

## k. Open questions (decided)

| ID | Question | Decision (owner, 2026-11-30) |
|---|---|---|
| OQ-F18-01 | Which events ship in the first slice? | Ticket lifecycle + conversation first; idle timers and incident/security second |
| OQ-F18-02 | Grants: reuse F14's scoped grants with a principal subject, or a plain permission list on the principal? | Reuse F14, so scope (team, category) works the same |
| OQ-F18-03 | One principal per n8n instance, or one per n8n flow? | Per flow: the audit trail names the flow and a leak revokes one flow |
| OQ-F18-04 | Timers: core-api idle timers (above), or n8n's Schedule node polling a query route? | core-api timers: business time and "once per stay" are ours to get right |
| OQ-F18-05 | n8n's storage: a database in our `db` container, or its own volume (SQLite)? | Its own database in `db`, a separate role with no grant on ours |
| OQ-F18-06 | May automation open a ticket (e.g. from a monitoring alert)? | Not in F18; it would reopen ADR-0059 |
| OQ-F18-07 | A runbook today starts only from the LLM's proposal in a review item. Should an automation be able to *request* one (a new route that opens a `runbook_approval` item)? | Not in F18; ask again once F18 is in use |
| OQ-F18-08 | n8n's licence (Sustainable Use) fits internal use; is that the deployment? | Yes: n8n is deployed for internal use only |
| OQ-F18-09 | The lifecycle's `trigger_n8n` callback output: map it onto fields, or retire it in favour of route calls? | Keep the gate, drop the output; route calls are the one write path |
| OQ-F18-10 | Rate limit per principal: the number? | 60 writes a minute, in `thresholds.yaml` |

## l. Cross-feature rules this feature leans on

BR-X-01, BR-X-02, BR-X-03, BR-X-06, BR-X-07, BR-X-08.

## m. Stays out of automation's reach

Routing decisions and the router; categories before handoff; review
decisions; security queues, alerts and release; PII reveal; access, roles
and grants; rollout flags and thresholds; KB authority and KB drafts'
approval; runbook approval and execution; agent turns; opening tickets.

## n. Build order

1. Event outbox and catalog, `ticket.*` and conversation events, payload v1 on F4 subscriptions. **Built 2026-11-30** in `apps/notifications` (the outbox it extends): `services/payload.py` (v1 body; a ticket whose text is withheld (held by security, or masking failed or found critical PII) goes without its subject and field values), `services/ticket_events.py`; `automation_events` moves to step 2.
2. Automation principals, tokens, `AutomationAuth`, tiers on routes, the gate (flag, security hold, hops, idempotency, rate limit), audit. **Built 2026-12-01** in `apps/automation`:
   - A principal is a staff user with the new `automation` base role (`SystemRole.AUTOMATION`, no permission of its own), holding one F14 custom role granted globally through `grants.grant` (OQ-F18-02).
   - Its token is `Authorization: Automation sta_…`; `SessionAuth` hands that scheme to `AutomationGate.authenticate`.
   - Every route's `require(..., automation=AutomationTier.…)` defaults to `NONE`; `WRITE` on move, fields, comment, reassign and priority, `READ` on a ticket's comments.
   - The grantable set is those routes' permissions plus the two the services behind them check (`teams:supervise`, `tickets:all-categories`).
   - `automation_events` was not needed: a write's `X-Automation-Event` is looked up in the webhook `Message` sent for it, whose body carries `hops`, and events raised inside the write carry the write's hops (from the audit context).
   - An idempotent replay answers `{"idempotent_replay": true, "write", "status_code"}`, not the first body; only an admitted write's key replays.
   - The admin routes are under `/api/automation` (`automation:manage`, held by managers and workflow admins).
3. Admin → Automation page. **Built 2026-12-01** at `/admin/settings/automation`: automation accounts (create from the grantable set, new token shown once, suspend, resume, revoke, each with a reason), idle timers (`workflows:manage`) and the last 50 writes.
4. `n8n` compose service, example flows, onboarding doc. **Built 2026-12-01**: profile `automation` (`n8n-db-setup` makes n8n's own role and database in `db`, then `n8nio/n8n:1.64.0` on :5678), two flows in `infra/n8n/flows/` (each checks `X-SmartTicket-Signature` on the raw body, names the event and uses its id as the idempotency key), setup in `infra/n8n/README.md`.
5. Idle timers and the sweep; incident and security events. **Built 2026-12-01**:
   - `automation_idle_timers` (workflow, status key, business minutes; `/api/automation/idle-timers`, `workflows:manage`, a reason on every change).
   - `IdleTimers.sweep` runs every `automation.idle_sweep_minutes` on beat. It counts the business time since the ticket entered its current status, on its team's calendar or the default one. It raises `ticket.idle` once per timer and stay (`automation_idle_notices`); a ticket that fails is audited and skipped.
   - `incident.confirmed` (confirm or declare) and `incident.resolved` carry no ticket, only the incident; `incident.ticket_linked` and `security.ticket_released` carry the ticket.
