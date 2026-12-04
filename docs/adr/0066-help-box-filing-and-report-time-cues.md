# ADR-0066: The Help Box files a ticket directly, and its cues are read when it is filed

**Status:** Accepted (2026-12-04). The owner chose direct filing and the six changes to the
enrichment spec that day.
**Date:** 2026-12-04
**Amends:** ADR-0060 decision 5 (every ticket comes from the agent or a late reopen)
**Extends:** ADR-0048 decision 10 (a ticket's cues), F17 §o
**Keeps:** ADR-0006, ADR-0034, ADR-0048 decision 11 (the router never reads the customer)

## Context

A customer working in the cloud console wants to report a problem with the resource in front of
them in one click. The console already knows the resource, and often the request that just
failed. Asking them to retell that to the chat agent loses it. Support also wants the context a
person would gather first: what changed, whether the platform is healthy, the account, and earlier
tickets.

## Decision

1. **`POST /api/requester/infra/help` opens a ticket** (`requester:help-box`, agent tier
   `NONE`). It amends ADR-0060 decision 5: the agent, a late reopen, or the Help Box. The ticket's
   source is `help_box`. Its pipeline run is like every other ticket's.
2. **The client sends only what the person chose**: the resource, a problem from a fixed list, an
   optional note and the failed request (its `req-<uuid>` ID, status, action and time). Who they
   are and which projects they hold come from their session and Keystone, never from the body.
3. **Code writes the ticket's text** from those choices; the note is masked inline with the rest.
4. **The resource must be in the person's own projects.** One that isn't is refused as
   `infra_not_found` and files nothing. When the cloud can't say, the ticket is filed and marked
   unconfirmed.
5. **One ticket per filing.** The body's `request_id` is unique per person, so a resent filing
   gets the first one's ticket; one still opening is refused with `help_box_in_progress` (409).
   A person may file `help_box.max_per_hour` tickets an hour; past it, `help_box_limit` (429).
6. **A report-time cue run** (`at_report`) is queued when the ticket is filed, behind the
   `ticket_cues` flag. It reads over the reporter's own projects, as a cue read: the resource's
   cues, plus for a server its placement, fault and console, for a volume its state; then the
   context: account, service health in the resource's zone with open incidents, changes from the
   audit log, the failed request, and earlier tickets about the resource or its project. The
   numbers it uses are in `thresholds.yaml` `enrichment:`.
7. **What it reads is bounded and masked.** At most `enrichment.console_lines` console lines and
   `enrichment.max_changes` changes; every free text is masked, and a line holding a secret is
   withheld. A failed request outside the reporter's projects is not shown.
8. **Cues stay staff-only and change nothing.** A host's state, the other services in its zone,
   raw faults and console lines are read for support and kept in cues, which only staff read. The
   customer's tier only raises the starting priority, as before; the router never reads the
   customer or a cue.
9. **The handoff run lists the filed resource first.**
10. **The problem filed chooses the extra cues** (`at_report` and `context` in
    `apps/infra/domain/cues.py`, pure): a server that can't be reached adds its security-group
    rules; a network always adds its ports; access denied, or a failed request answered 401 or
    403, adds the reporter's roles, API keys and refused requests; quota, won't start or a 413
    adds the project's quotas and the zone's free host room; security or access denied adds the
    refused requests in the reporter's projects by address, with `enrichment.failure_burst` from
    one address marked a burst. Host room counts only hosts that are up, and is read for staff
    like a host's state (decision 8).

## Consequences

- The cloud-sim adds what these reads need: zones and hosts, an audit log (`/audit/v1/events`)
  with each request's address, service lists, console output, a `GET /identity/v3/domains/{id}`,
  quota sets, hypervisor capacity and a person's API keys.
- A ticket can have three kinds of cue run: at report, at handoff, and linked by a person. The
  Cues panel shows the report run with the latest handoff run.
- An open incident is shown in the health cue, never linked automatically: linking stays a person's
  call (F7).

## Rejected

- **Enriching in the browser.** The client would choose what support sees, and a person could
  send any project's context.
- **A shared form route.** The fixed problem list and code-written text are what keep the filing
  short and the text safe to read.
- **Linking the ticket to an incident automatically.** F7 keeps that a person's decision.
- **Running a runbook from the filing.** ADR-0006: a runbook always goes to a person.
