# ADR-0056: The cue overview ranks four more signals

**Status:** Accepted (2026-11-29, by the owner). The agent reading the
overview, part of the first draft, was built, run and removed the same day
(*Rejected: the agent reads the overview*).
**Date:** 2026-11-29
**Amends:** ADR-0048 decision 10 (the overview set gains four parts)
**Touches:** core-api `apps/infra/domain/cues.py`, `apps/infra/services/cues.py`

## Context

A ticket's cues (F17 §o) run the overview set when the ticket names nothing:
firing alerts, servers not running, the servers with the most error lines,
the volumes nearest their IOPS quota and the highest CPU. A full root disk,
a slow volume, memory pressure or packet loss showed only when an alert was
firing for it.

## Decision

1. **The overview set gains four ranked parts:** highest memory, fullest root
   disk, slowest volume reads and most dropped packets. Each, like the CPU
   part, reads one value a resource over the whole window (a gauge's peak, a
   counter's average rate) and lists the top `cues.overview_top`.
2. **Ranked, not flagged.** No part says what is normal: there are no
   baselines, and a flag would need hand-set numbers per metric. The
   technician reads "Slowest reads: vol-db-01 120 ms" and judges it.
3. **A resource with several series is listed once,** at its highest value.

## Consequences

- An overview cue run holds nine parts instead of five, and sends four more
  Prometheus queries.
- No new tunable: the parts use `cues.overview_top` and the run's window.

## Rejected: the agent reads the overview

The first draft also gave the chat and the console agent the overview set
over a window they chose (`my_infra_overview`, `infra_overview`), with each
overview row counting as a read for ADR-0054's R1. Round 9 of the live cases
(2026-11-29) fell from 21 to 15 of 27 original runs and from 66 to 39 of 72
held-out runs:

- Jev opened nearly every turn with the overview and replied after it, at
  0.33 to 0.41: no knowledge-base search after "How do I fix it?"
  (HO-F15-16..18), no change prepared after "restart app-02" (HO-F15-20).
- With four servers and three rows a part, nearly every resource sat in some
  row, so R1 passed after one call and no longer asked for an aimed read.
- Over the long windows the agent chose, the overview showed faults left by
  earlier rounds, and replies reported problems the case never set up.

The owner's call: the agent gets only what a step needs, so it reads narrow
answers one step at a time. The tools and their routes were removed;
EC-F15-06's "ask instead of looking" is left to the evals (ADR-0054).
