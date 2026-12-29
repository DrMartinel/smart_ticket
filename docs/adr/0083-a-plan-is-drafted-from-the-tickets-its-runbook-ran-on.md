# ADR-0083: A plan is drafted from the tickets its runbook ran on, and runs at hand-off without a tick

**Status:** Superseded by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29), except decision 1 (staff run a cloud runbook) and the `server.power` cue of decision 8, which hold. Was: Accepted (2026-12-24, by the owner); built 2026-12-24..25
**Date:** 2026-12-24
**Changes:** ADR-0079: the seeded plan, what counts as history (decision 9), and point 1 of its second 2026-12-22 amendment
(the customer's tick), which the owner had not reviewed and now rejects; its 2026-12-23 amendment, point 8 (how far back a stop is seen)
**Keeps:** ADR-0079's verified beliefs, fixed guards, replay floors, holdout, shadow period, goal check and "a person turns it live";
ADR-0081; ADR-0082
**Touches:** core-api `apps/plans`, `apps/itsm_mock` (`InfraExecutor`), `apps/infra` (one cue), `apps/agent` (the tick),
`thresholds.yaml`; chat (the tick's box); console (the runbook's page). No prompt or ai-engine wire field changes.
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md) BR-F23-04, 12, 13, 15, 20, 23, 24, 25

## Context

The owner's plan was: take the resolved tickets a runbook was executed on, draft a plan from them, replay and revise it, and
let a person approve it. The runbook then runs by itself when a ticket is handed off. The build departs from that in four ways:

- The only plan, `start_stopped_server`, was written by hand in a migration.
- The history reads `start` changes in the audit log and never reads `RunbookExecution`.
- Staff can't run `RB-START-SERVER`: `InfraExecutor` refuses every run that is not a plan's. So the tickets the owner
  meant to learn from can't exist.
- A plan acts only if the customer ticked "Let support start <name> for me". The box appears only when the chat has already
  prepared a start the customer could confirm themselves, so a plan mostly saved them one press.

## Decision

1. **Staff can run a cloud runbook from a ticket.** The run names one server the ticket's hand-off cues linked, needs
   `runbooks:execute` and `infra:operate`, and sends the change once through `InfraChanges` as that person. A lost answer is
   `unknown`, never sent again. It is a `RunbookExecution` like any other.
2. **A plan's history is its runbook's executions.** The right fix is a succeeded staff execution of that runbook on the server, on
   a ticket resolved and never reopened, or a live plan's start as ADR-0079 counts it. The counterexamples are resolved
   tickets where the goal is confirmed and the guards pass, and nobody started the server.
3. **A start made without the runbook is left out**, neither right nor wrong. Counting it as wrong would punish a plan for the
   fix staff chose; counting it as right would learn from tickets the runbook never ran on.
4. **Recurring runs offer a plan.** Once a runbook with a goal and no plan has `plans.min_runs_to_draft` succeeded runs on real
   tickets that count as the right fix, its page offers "Draft a plan from these tickets". A person presses it. The loop starts from
   no conditions, writes version 1 as a draft, and stores which tickets it learned from.
5. **No plan is seeded.** The goal and the runbook stay written by people: a goal needs a success check in code.
6. **A live plan runs at hand-off only**: after the cue run of the ticket's first hand-off. A reopened ticket, a second
   hand-off and a re-check start nothing.
7. **The tick is removed** from the chat, the guards, the turn and the replay. Nobody is asked before a live plan acts.
8. **A deliberate stop is seen for `plans.stop_lookback_days`**, not 120 minutes. A new hand-off cue, `server.power`, holds the
   server's last successful start, stop or reboot in that period. A stop blocks. So does a read that failed or was cut short before
   it found one. A full read with no power change does not block.
9. **Versions approved under the old rules act no more.** They were proven only on ticked tickets, so without the tick they
   would act more widely than anyone approved. The migration retires every version in `shadow` or `live` and deletes the seeded
   version 1 only if nobody tested or changed it.

## Consequences

- **This relaxes a guardrail, at the owner's choice.** The tick was added because, in simulation, a plan started servers for people
  who had written "make sure nobody starts it". The ticket's text is not a verified belief, so no guard reads it. Decision 8
  covers a server someone turned off in the period. A server that crashed and that its owner wants left off can still be started;
  the counterexamples, the shadow period and staff are the only checks on it.
- A plan reaches people who only reported that their server is down, which is the case F23 was written for.
- History starts empty. Nothing can be drafted until staff have run the runbook enough times, and hand-off cues stored before
  decision 8 hold no `server.power`, so their tickets can't support a plan. The 61 tickets seeded on the dev database don't count.
- Staff who go on starting servers from the cloud page teach the system nothing. The runbooks report already counts those fixes by hand.
- Password and access runbooks collect runs but offer no plan: they have no goal that code can check.
- Hard rule 7 in CLAUDE.md is unchanged. The guard list in its "When a runbook runs by itself" row loses the tick when this is built.

## Alternatives considered

- **Keep the tick for approval and live runs, and use older runs for the draft only.** The owner rejected the tick: the runbook is
  meant to run at hand-off without asking.
- **Read from the text whether the customer wants the server left alone.** A model's output would gate a change (hard rule 7).
- **Count starts made by hand as the runbook's runs.** The change is the same and history would fill sooner, but the plan would not come
  from tickets its runbook ran on. Rejected by the owner: only runbook runs count.
- **Raise `enrichment.changes_lookback_minutes` to 30 days.** It also sets what staff and other conditions read as recent changes,
  and its 10-change cap could hide the stop.
- **Draft a plan automatically at the count.** A person asks for it, as with every other suggestion (ADR-0082).
