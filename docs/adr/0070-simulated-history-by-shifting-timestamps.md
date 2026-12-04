# ADR-0070: Simulated history comes from shifting a day's timestamps

**Status:** Proposed (2026-12-04)
**Date:** 2026-12-04
**Builds on:** the simulated day (`tools/simulate`, 2026-11-05), ADR-0004 (core-api owns every write)
**Keeps:** the simulator writes only through the API; audit tables stay append-only

## Context

The simulator acts out people through the same HTTP calls the console and the
chat app make. Everything it writes is stamped with the real time, so a run
leaves one day of data. Reports, SLA breaches, CSAT trends, idle timers and
the weekly views need weeks of history to show anything worth reading.

There were three ways to get that history:

- **Fake the clock** in core-api and its workers. Postgres `now()`, Keycloak
  token times and Celery's schedule would still run on the real clock. Making
  them agree means patching every service.
- **Run for real weeks.** This gives true timestamps, but nobody waits three
  weeks to fill a dev database.
- **Run a day, then move what it wrote back.**

## Decision

1. **The simulator runs N days, oldest first.** After each day it calls
   core-api's `shift_sim_time --since <day start> --days <N - day>`. That
   moves every `timestamptz` and `date` value at or after the day's start back
   by whole days. Earlier days are already behind the next day's start, so a
   value is moved only once, by the right amount.
2. **Times set during the day that point into the future move with it,** such
   as SLA due times, leave dates and silences, because they were computed from
   that day's "now".
3. **A moved value never goes below the row's own older timestamps.** For
   example, a ticket raised before the run and resolved during it keeps
   `resolved_at ≥ created_at`.
4. **Some tables are never moved.** Tables an append-only trigger guards
   (`audit_log`, `pii_access_log`) stay as they are: the audit keeps the real
   time of every action, and no trigger is turned off. `django_migrations` and
   `sla_holidays` (real calendar dates) stay too.
5. **The command refuses outside the development and test settings, and
   without `--yes`.** It is the one direct database write in the simulation.
   The simulator itself still writes only through the API.

## Consequences

- Reports, SLA, CSAT and workload pages show two weeks of plausible history
  on a dev stack.
- The audit log and the PII access log disagree with the tickets' dates. A
  reader sees the run's real time there.
- Timestamps inside JSON payloads, such as event payloads and
  `thresholds_used`, are not moved.
- SLA breaches and idle timers fire on the real day after a shift, so they can
  land up to a day later than they would have.
- Prometheus and Elasticsearch history is not backfilled: the cloud pages show
  only what cloud-sim emitted since it started.
- A database the simulator has run on is not fit for anything but
  development. That was already true of a simulated day.
