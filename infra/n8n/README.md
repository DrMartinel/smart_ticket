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

## Connect one flow

Each n8n flow gets its own automation account (OQ-F18-03):

1. **Admin › Settings › Automation** → *New automation account*, e.g.
   `remind-waiting`, with only what the flow needs (here: comment on a
   ticket). Then *New token*, and copy it: it's shown once.
2. In n8n, **Credentials** → *Header Auth* named `Smart Ticket automation`:
   name `Authorization`, value `Automation <the token>`.
3. **Import** a flow from `flows/` and open its *Smart Ticket event* node for
   the production URL, e.g. `http://n8n:5678/webhook/smart-ticket-idle`.
4. **Admin › Settings › Webhooks** → *New subscription*: that URL, the events
   the flow reacts to, and `N8N_SMART_TICKET_WEBHOOK_SECRET` as its signing
   secret (each flow's *Verify signature* node checks it).
5. Activate the flow.

## The examples

| Flow | Reacts to | Does |
|---|---|---|
| `remind-waiting.json` | `ticket.idle` at `waiting_on_requester`; set an idle timer for it in Admin › Automation | Posts a public reminder |
| `note-p1-handoff.json` | `ticket.handed_off` with priority P1 | Posts an internal note to page on-call |

Every write names the event it reacts to (`X-Automation-Event`) and uses its
id as the `Idempotency-Key`. A redelivered event then changes nothing, and two
flows that answer each other stop at `automation.max_hops`.

## What a flow can't do

The automation flag in **Admin › Rollout** stops every automation write at
once. A blocked ticket, or one in a security queue, refuses every write.
Routing, review decisions, access, PII, runbooks and opening tickets are out
of reach whatever an account is granted (F18 §m).
