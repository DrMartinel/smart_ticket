# n8n, the automation engine (F18, ADR-0062)

n8n holds the logic: conditions, branches, delays, other systems. Smart
Ticket tells it what happened (signed webhook events) and takes its changes
back only through core-api routes, as an automation account behind the write
gate (spec `docs/requirements/phase-2/06-F18-automation.md`).

## Start it

1. Copy the `N8N_*` lines from `.env.example` into your `.env`, and add `n8n`
   to `LIFECYCLE_WEBHOOK_ALLOWED_HOSTS` (a value changed in the template
   doesn't reach an existing `.env`).
2. `docker compose --profile automation up -d`. `n8n-db-setup` makes n8n's own
   database and role in `db` once, then n8n starts on http://localhost:5678.

## Set up every flow at once

```bash
infra/n8n/provision.sh <username of a manager>
```

Each flow in `flows/manifest.json` gets its own automation account (OQ-F18-03), with only the
permissions it needs, and a new token. It also gets its webhook subscription (to
`http://n8n:5678/webhook/<path>`, signed with `N8N_SMART_TICKET_WEBHOOK_SECRET`), its idle
timers, and an n8n Header Auth credential `Smart Ticket <account>`. The flows are then imported
and turned on.

Running it again rotates the tokens and duplicates nothing. To set one flow up by hand, follow
the same steps in Admin › Settings › Automation and Admin › Settings › Webhooks, then import the
flow in n8n.

## The flows

Every flow:
- verifies `X-SmartTicket-Signature` on the raw body;
- decides one action from the event and the ticket snapshot;
- never acts on a ticket whose text is withheld (`text_withheld`).

Each write names the event it reacts to (`X-Automation-Event`) and carries a per-step
`Idempotency-Key` (`<event id>:<step>`), so a redelivered event changes nothing. Every write
is checked. A refusal (a strict workflow's transition, a version conflict, the automation flag
off) becomes an internal note telling staff what to do by hand.

| Flow | Reacts to | Does |
|---|---|---|
| `waiting-ladder.json` | `ticket.idle` at `waiting_on_requester` (timers at 1440 and 3360 business minutes, about 3 and 7 working days); `ticket.requester_replied` | Day 3: a public reminder. Day 7: a closing note, then a move to `resolved`; if the workflow refuses (strict), it tries `in_progress` then `resolved`, else notes staff. A reply while waiting: back to `in_progress`. |
| `sla-guard.json` | `sla.warning`, `sla.breached` | A warning: an internal note with the due time. A breach: raise to P1 (with the snapshot's `updated_version`) and note the team lead; already P1, note only. |
| `incident-follow.json` | `incident.ticket_linked` | An internal note with the incident, its title, severity and size; an escalated ticket moves to `investigating` when its workflow has it. |
| `vip-lane.json` | `ticket.handed_off`, `ticket.rated_low` | An `enterprise` customer's hand-off below P2: raise to P2 and note. A low rating: ask the team lead to follow up. |

A flow reads its ticket's workflow (`GET /api/lifecycle/workflows/{ticket.workflow_id}`,
automation tier `READ`) to turn a status key into the id a move needs.

## What a flow can't do

The automation flag in **Admin › Rollout** stops every automation write at
once. A blocked ticket, or one in a security queue, refuses every write.
Routing, review decisions, access, PII, runbooks and opening tickets are out
of reach whatever an account is granted (F18 §m).
