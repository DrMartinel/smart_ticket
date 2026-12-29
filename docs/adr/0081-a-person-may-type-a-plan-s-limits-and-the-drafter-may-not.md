# ADR-0081: A person may type a plan's limits, and the drafter may not

**Status:** Superseded by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29). Was: Accepted (2026-12-24), by the owner in conversation; the points under "Details" are the agent's and the owner has not
reviewed them one by one
**Date:** 2026-12-24
**Changes:** ADR-0079 decision 3 ("never a literal number") and its amendment's coverage rule, for facts added after an approval
**Keeps:** ADR-0079's verified beliefs, fixed guards, replay floors, holdout, shadow period and goal check; ADR-0001
**Touches:** core-api `apps/plans` (`beliefs.py`, `predicates.py`, `coverage.py`, `loop.py`, `Plan.conditions`), `BeliefOut.unit`,
the console's conditions form. One new threshold, `plans.loop_late_minutes`; no setting, prompt or ai-engine wire field changes.
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md) BR-F23-01, BR-F23-03, BR-F23-12, BR-F23-14

## Context

A plan could read nine facts, mostly verdicts, and compare two of them with one preset each. The handoff cues already
store more about the server: CPU, memory, alerts, earlier tickets, when its state last changed. Most of those have no
verdict (core-api's `concern()` never judges CPU), so "is OK" can't be said about them. What a person can say is "CPU was
at most 90%", and the right number depends on the plan, not on the system. A new `plans.bounds` key by pull request for
each one would put that out of reach of the workflow admins who own plans.

## Decision

1. **More verified facts.** Measured: `server.cpu.peak` and `.latest`, `server.memory.peak` and `.latest`,
   `server.minutes_since_change`. Counted: `server.alerts.count`, `context.history.tickets`. Verdicts:
   `server.alerts`, `context.account`, `context.quota`, `context.access`, `context.security`, `context.request`.
   All are read from stored cue evidence, the same way live and in replay.
2. **A person may type a limit**: `{"number": n}` beside `{"threshold": key}`. A share is from 0 to 1 (typed as a
   percentage), a count or minutes a whole number from 0. Measures take "at most" and "at least"; only counts also
   take "exactly", since a measured value almost never equals a number.
3. **The drafter may not.** It is not shown the new facts, may not name them, and may not type a limit; `lint(drafted=True)`
   refuses a draft that does. Conditions only a person may write stay in the plan while it drafts around them, and only core-api's own
   pruning (too few tickets change) removes one.
4. **An unread fact never passes**, whatever the limit. An empty alerts or history cue is a count of 0; an empty CPU cue is unread.

What makes a typed number safe is what already made conditions safe: it can only narrow what the fixed guards allow,
and the version must still pass the replay, the holdout and the shadow period.

## Details

- **Coverage.** A version approved before a fact existed is not held back by it: its record has no entry. An empty record
  still covers nothing. For the new numbers coverage asks only whether they were read; the ranges between `plans.bounds`
  mean nothing for a percentage. The quota, access, security and request cues are read only on tickets that call for
  them, so one nobody asked for counts as "no problem" there. One that was asked for and could not be read is unread like any
  other, and a problem no correct start had still stops the plan.
- **A version that could never act is not approved.** When fewer than `plans.min_covered_starts` right starts agree on a fact,
  nothing about it is covered and the plan would stay silent for good, so approval refuses it as short of tickets.
- **Pruning removes one condition at a time**, the one that changes least first and a person's own last among equals. A drafted
  condition that says what a person's already says is dropped, so the two can't hide each other's effect. When a person's
  conditions fill the plan, no draft is asked for (`no_room`).
- **Minutes since the change** run from the server's `updated` time to the end of the cue run. A change dated after the run
  (simulated history has some) is unread.
- **A preset and the same number typed are the same condition**, and so are "at most 0" and "exactly 0" of a count, so retyping one doesn't earn a second read of the holdout.

## Consequences

- Typed limits make it easier to nudge a failed plan: 90% and 91% are different conditions, each with its own holdout read, as any
  other edit already was. The shadow period on new tickets is the check that nudging can't pass.
- CLAUDE.md's "no magic numbers" stands for code. A typed limit is data on a plan version, with its author and reason.
- Coverage doesn't stop a plan at a CPU level history never showed; a person who cares adds the condition.
- "Suggest improvements" can't find a rule about the new facts. Showing them to it changes what the drafter reads and needs its eval first.

## Alternatives considered

- **Give CPU, memory and history a verdict in `verdicts.py`.** One system-wide number decides for every plan, and it would
  change what the cues show on every ticket.
- **More `plans.bounds` presets.** Safe, but each new number is a pull request.
- **Console text as a fact.** The customer's own server writes it, so it isn't verified.
- **"Less than" and "greater than".** They add two choices and nothing "at most" and "at least" can't say.
