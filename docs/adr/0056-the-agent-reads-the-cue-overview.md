# ADR-0056: The agent reads the cue overview

**Status:** Accepted (2026-11-29, by the owner: "a health-overview read is a
good idea, giving the agent a comprehensive overview of the system"; the
staff tool too, and the new parts on ticket cues too)
**Date:** 2026-11-29
**Amends:** ADR-0048 decision 10 (the overview set gains four parts, and a
person or their agent can read it)
**Builds on:** ADR-0046 (the agent acts as the user), ADR-0052 (Jev decides
each step), ADR-0054 (the guard's R1 and R4)
**Touches:** core-api `apps/infra/domain/cues.py`, `apps/infra/services/cues.py`,
a new `apps/infra/services/overview.py`, `apps/infra/views.py` and its schemas;
ai-engine `agent/tools/infra.py`; `evals/agent_live/run_cases.py`,
`evals/golden/agent_cases.jsonl`

## Context

In round 8 of the live agent runs (2026-11-29), EC-F15-06 ("It was really slow
yesterday afternoon.") passed 1 run of 3. The time window was right in every
run. In two runs the agent listed the person's four servers, saw no alert, and
asked which server was slow. In the third it queried CPU only and said
nothing stood out, while `vol-db-01`'s reads had been slow.

With nothing named and no alert, finding out means a metric query per signal:
CPU, memory, disk, read latency, IOPS, dropped packets. Jev weighed that
against asking and asked, at about 0.45. The same gap sits under EC-F15-01
and HO-F15-24. A prompt sentence would be another per-case rule (ADR-0054's
context).

The ticket cues (F17 §o, ADR-0048 decision 10) already had an overview set
for a ticket that names nothing: firing alerts, servers not running, the
servers with the most error lines, the volumes nearest their IOPS quota and
the highest CPU. Code writes each part's summary in numbers and names, and a
backend that fails fails only its own part.

## Decision

1. **The overview set gains four ranked parts:** highest memory, fullest root
   disk, slowest volume reads and most dropped packets. Each, like the CPU
   part, reads one value a resource over the whole window (a gauge's peak, a
   counter's average rate) and lists the top `cues.overview_top`. Ticket cues
   show them too.
2. **Ranked, not flagged.** No part says what is normal: there are no
   baselines, and a flag would need hand-set numbers per metric. The agent
   reads "Slowest reads: vol-db-01 120 ms" and judges it.
3. **A person or their agent reads it over a window they choose:**
   `POST /api/requester/infra/overview` (`infra:read:own`, over their own
   Keystone projects) and `POST /api/infra/overview` (`infra:read`, every
   project), both `AgentTier.READ`. The tools are `my_infra_overview` on the
   chat and `infra_overview` on the console. The customer answer carries no
   Prometheus link, like the other customer reads.
4. **The window is checked once, before any read,** by the same checks a
   metric query runs (R4's window, then the range cap), and a refused window
   is recorded as one refused query.
5. **An overview row is a read of the resource it names.** Each row with a
   resource id gets that resource's ref, so R1 counts it, as it counts a
   listing's row. A resource the overview does not list still needs its own
   read.
6. **A summary is untrusted unless every name it holds is plain** and the
   injection screen passes it, because the names come from the cloud.

## Consequences

- The agent can look before asking in one step. Whether it does is for the
  live cases to show; no prompt changed.
- A ticket's overview cues hold nine parts instead of five, read by four more
  Prometheus queries a run.
- The grader's `reads_on` asks a successful POST read again too, so an
  overview or metric answer's rows count the way R1 counts them.
- EC-F15-06 now also needs a read aimed at `vol-db-01`, so a CPU-only look no
  longer passes; EC-F15-07 needs two reads on `db-01`, its row in a listing
  or the overview included, instead of `get_my_server` by name.
- The overview reads the whole scope. A staff overview over every project is
  one query a part, cut to `infra.max_result_bytes` like any other answer and
  shown as cut, never as complete.

## Alternatives considered

- **A sentence in `agent_decide` telling Jev to query before asking.** That
  is the per-case rule ADR-0054 set out to stop.
- **Flags against a normal range in `thresholds.yaml`.** Hand-set numbers per
  metric, with nothing to set them from yet.
- **A chat-only set apart from the ticket cues.** Two sets to keep in step;
  the owner chose one.
- **A project filter on the overview.** Left out for now: the agent can narrow
  with the per-resource reads once the overview points it somewhere.
