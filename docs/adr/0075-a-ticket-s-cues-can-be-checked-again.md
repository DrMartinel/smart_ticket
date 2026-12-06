# ADR-0075: A ticket's cues can be checked again

**Status:** Accepted (2026-12-06, the owner's answers in the planning thread); built 2026-12-06.
**Date:** 2026-12-06
**Builds on:** ADR-0074 (a category carries its cues), ADR-0048 §10 (a ticket's cues), BR-F17-18 (cues change
nothing about the ticket)
**Touches:** core-api `apps/infra` (`Cues.recheck`, `Collector.repeat`, `domain/verdicts.py`, `CueRun.rechecks`,
`TicketCue.change` and `before`) and `POST /api/tickets/{public_id}/cues/recheck`; `thresholds.yaml`
`cues.recheck_cooldown_seconds`; admin-console Cues tab

## Context

A cue is a snapshot taken at handoff. A resolver who has fixed the problem has to read the cloud again by hand to
learn whether it is fixed. The Cues tab also decided in the browser which cues are a concern.

## Decision

1. **A person re-checks.** `POST /api/tickets/{public_id}/cues/recheck` (`infra:read`, a ticket the person reaches)
   queues a run that reads again every cue of the ticket's latest handoff, report or re-check run, about the same
   resources, as that person. A re-check never changes the ticket.
2. **What a cue says is wrong is decided in core-api.** `concern(template, status, evidence)` gives `warn`, `danger`
   or nothing from stored evidence; the console only shows it.
3. **Each repeated cue records how it stands** against the cue it repeats: `cleared`, `still`, `worse`, `new` or
   `unknown`, with the earlier summary. A cue that could not be read again is `unknown`, never `cleared`.
4. **A re-check is not repeated at once.** One more than a cooldown (`cues.recheck_cooldown_seconds`) after the last,
   and none while one is running, else `recheck_too_soon`; a ticket with no cues gives `nothing_to_recheck`.

## Not decided

Showing the result when the ticket is resolved, and a gate on resolving, wait for a later change.
