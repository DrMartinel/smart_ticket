# ADR-0074: A ticket category carries its cues

**Status:** Accepted (2026-12-06, the owner's answers in the planning thread); built 2026-12-06.
**Date:** 2026-12-06
**Builds on:** ADR-0048 §10 (a ticket's cues), ADR-0049 (categories are rows), ADR-0045 (URN permissions)
**Touches:** core-api `apps/infra` (`CategoryCueTemplate`, `CueProfiles`, `templates_for`, `Cues.handoff_outcome`) and
`PUT /api/infra/categories/{slug}/cue-templates`; admin-console Settings → Categories

## Context

A handoff run read the cloud overview, the reporter's account and platform health for every ticket whose reporter had
a Keystone project, whatever the ticket was about. A billing ticket got CPU and disk cues; an access ticket did not
get the reporter's access unless the Help Box problem said so.

## Decision

1. **A category carries a baseline of cues.** `category_cue_templates` holds, per category, the templates its tickets
   read at handoff: the cloud overview as one entry (`overview`), the reporter's account, platform health, the
   reporter's access and recent security events. Templates stay in code; which category carries which is data.
2. **Only what needs no resource or request is offered.** A template that reads a linked resource or a request is
   driven by the ticket's own evidence, never by its category (`NEEDS`, `BASELINE_OFFERED`).
3. **Evidence adds to the baseline.** A linked resource, a request id, an access-denied status or the Help Box
   problem add their templates, as before.
4. **The report-time run is unchanged.** A Help Box ticket has no category when it is filed; its handoff run applies
   the baseline once the category is chosen.
5. **A manager edits it** with `categories:cues` (locked, manager only) and a reason; the change is audited as
   `category_cues_changed`. A ticket whose category carries nothing and names no resource ends its run as
   `not_configured`, shown as text.
6. **Seeded:** compute, storage and network carry the overview, account and health (today's behaviour); access
   carries account, access and security; security carries security, access and account; the rest carry nothing.

## Not decided

Templates that need no cloud (a billing module's) and a `NO_CLOUD_USER` that applies only to cloud templates wait for
the first such template. Re-checking a cue and showing whether it is healthy are a later change.
