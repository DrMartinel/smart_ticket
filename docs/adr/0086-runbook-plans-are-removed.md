# ADR-0086: Runbook plans are removed; a person runs every runbook

**Status:** Accepted (2026-12-29, by the owner)
**Date:** 2026-12-29
**Supersedes:** ADR-0079, ADR-0081, ADR-0082; ADR-0083 except its decision 1 (staff run a cloud runbook) and the
`server.power` cue of its decision 8; ADR-0084 except the `RB-REBOOT-SERVER` runbook itself
**Restores:** ADR-0072's "a runbook never runs by itself", and hard rule 7 as it read before F23
**Touches:** core-api `apps/plans` (deleted) and its hooks in `apps/infra`, `apps/itsm_mock`, `apps/reports`,
`apps/notifications`, `apps/rollout`, `apps/tickets`; ai-engine `POST /v1/plans/draft`; console; evals; `thresholds.yaml`
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md), withdrawn

## Context

F23 let a runbook run by itself when an approved plan's conditions held on verified beliefs. The owner finds it too
heavy for what it gives:

- The beliefs come only from fixed cue templates, so a plan can adapt to very little.
- Each kind of fix needs a goal written in code. Two exist, start and reboot a server.
- It costs an app of about 8,300 lines, a drafter with its prompts and evals, a replay, a shadow period and 2,300 lines
  of console, all to save a person one press of Run.

No plan was ever live on the dev database, so no ticket loses anything it had.

## Decision

1. **Plans are deleted, not switched off**: the app and its four tables, the drafter, the `runbook_auto` flag, the
   `plan.*` notifications, the `plans:` thresholds, the plan evals and the console pages.
2. **A runbook runs only when a person with `runbooks:execute` presses Run.** `runbooks.execute` and the worker's
   `runbooks.run` refuse any other run, with no exception.
3. **What is useful without plans stays**: the catalog and its executors, the AI's suggestion on a ticket, staff running
   `RB-START-SERVER` and `RB-REBOOT-SERVER` on a server the hand-off linked, the `server.power` cue and a person's re-check.
4. **`Ticket.is_simulated` is removed.** It was added so plans would not learn from simulated tickets, and nothing else
   reads it. `shift_sim_time` still moves timestamps.
5. **The cue's look-back setting moves** from `plans.stop_lookback_days` to the cue settings, with the same value (30 days).
6. **History stays history**: audit rows, eval results, old comments and the superseded ADRs are kept.

## Consequences

- A guardrail gets stricter: no change is made to a customer's server unless a person asked for it.
- A server that is simply off waits for someone to press Run, as before F23.
- The five plan `ReasonCode`s go once no stored row uses them; otherwise they stay as names for old rows.
- Bringing plans back means recovering the code from git history (last present in `b8645de9`) and a new ADR.

## Alternatives considered

- **Turn the flag off and keep the code.** It would still have to be maintained, tested and explained.
- **Keep the plans but widen the beliefs.** Every new belief and goal is more hand-written code, which is the cost being removed.
- **An agent that investigates and proposes a runbook with evidence.** Discussed, not decided, and not part of this ADR.
