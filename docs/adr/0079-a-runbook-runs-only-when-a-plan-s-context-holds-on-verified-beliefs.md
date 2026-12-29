# ADR-0079: A runbook runs by itself only when a live plan's context holds on verified beliefs

**Status:** Superseded by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29). Was: Accepted (2026-12-18; the owner chose the design 2026-12-17..18, F23 §k, and asked for TODO 48 to be
completed before merge, its acceptance included)
**Date:** 2026-12-18
**Changed by:** [ADR-0081](0081-a-person-may-type-a-plan-s-limits-and-the-drafter-may-not.md) (decision 3: a person may type a limit; coverage of facts added later)
**Supersedes:** ADR-0072 decision "a runbook never runs by itself", and hard rule 7 as worded in CLAUDE.md
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0003 and ADR-0071 (no self-confidence decides),
ADR-0038 (the runbook catalog), ADR-0048 (the cloud as one caller sees it), ADR-0051 (flags on by default),
ADR-0074 and ADR-0075 (cues and re-checks), ADR-0076 (similar tickets never used before handoff)
**Touches:** core-api new `apps/plans` (`runbook_plans`, `plan_intentions`, `plan_evaluations`, `plan_loop_runs`),
`ExecutorKind.INFRA`, `InfraChanges.for_plan`, `Cues.plan_recheck`, `FlagBranch.RUNBOOK_AUTO`, `thresholds.yaml`
`plans:`, `Ticket.is_simulated`, new `ReasonCode`s; ai-engine `POST /v1/plans/draft`, `plan_draft.v1`, `PLAN_DRAFT_*`
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md)

## Context

ADR-0072 made a runbook advice: it routes like any ticket and only a person pressing Run executes it. That is safe,
but the commonest cloud tickets ("my server is down" when the server is simply `SHUTOFF`) wait in a queue for a step
the system could take and check itself.

The obvious way to automate it, letting a model pick a runbook from its description, is exactly what the repo exists
to prevent: a description is text, the model's choice is a proposal, and a runbook changes the world. What is
needed is the BDI agent's plan selection (AgentSpeak/Jason): a plan is `trigger : context <- body`; it is
*applicable* only when its context holds on the agent's belief base; a selection function commits to one plan, which
becomes an *intention*; a declarative goal (Winikoff et al., KR 2002) carries a success condition checked after the
body, because a body can finish without the goal being reached.

This repo already holds the pieces: verified beliefs (cue evidence read from the cloud over the reporter's own
projects, with `concern` verdicts, ADR-0074), a success check (`compare` of a re-read against the cue it repeats,
ADR-0075), intentions (`runbook_executions`) and a hand-off to people.

## Decision

1. **Beliefs are verified or they are not beliefs.** A plan's context reads only *verified* beliefs: the handoff cue
   run's stored evidence and its `concern` verdicts, the resource's project being one of the reporter's Keystone
   projects as read for that run, the ticket's incident link, and the run history of plans. Nothing an LLM or Jev
   wrote (`proposed_*`, the category, a runbook proposal, a description) is a belief, and no context predicate may
   name one. An import test enforces that `apps/plans/domain` imports no proposal or signal type.
2. **Goals are a closed enum, each with a success condition in code.** The first and only goal is
   `server_running`: confirmed when the server's `server.state` cue has a `danger` concern and the status is
   `SHUTOFF`, reached when a re-read of that cue compares `cleared`. Access-request goals are out (they have no
   state to verify before or after).
3. **A plan is a row: goal, runbook, context, version, state.** Context is a list of predicates in a closed grammar
   (`belief` from a fixed list, `op` from a fixed list, `value` an enum member or a `thresholds.yaml` key, never a
   literal number, id, name, address or date). Plans live as Admin rows (the owner's choice, like runbooks under
   ADR-0043); a change to a plan's context or runbook makes a new version, which starts in `draft`.
4. **Fixed safety guards sit outside the plan.** Before any plan's context is read, code requires: the ticket
   handed off, not resolved, not in security's hold, with no mass incident; the cue run `done`; the
   resource linked from the reporter's projects; the runbook active and catalog-approved; no intention on the same
   resource within `plans.recent_run_minutes`. A loop or an editor cannot remove these, and the pruning of
   predicates that change too few tickets never sees them. `runbook_auto` gates only the live act: with it off,
   shadow plans still record what they would have done.
5. **Selection is pure.** `select(plans, beliefs, thresholds)` returns the one applicable plan, or a reason none is.
   Two applicable plans for one goal are none (`plan_ambiguous`, an internal comment and the assignee's notice):
   code never tie-breaks on anything a model said.
6. **States: `draft → approved → shadow → live → retired`** (`approved` is a passing replay recorded on the version;
   the stored state goes straight from `draft` to `shadow`). A draft is approved only when core-api's own replay
   on stored history clears the floors in `plans:` (false-fire precision 1.0 on validation and on the real-ticket
   holdout, every context predicate changing at least `min_predicate_impact` tickets); the holdout is replayed once
   per version and the result stored. Approving needs `runbooks:execute`; the person who started the offline run
   may approve (the floors gate it). Approval puts the plan in `shadow`: it records what it would have done for
   `plans.shadow_days`, then a person with `runbooks:execute` and `infra:operate` turns it live. Each time a live plan acts, code checks
   that this person is still active and still holds both; otherwise it sends nothing and tells a person
   (`runbook_send_failed`). Any change to a live plan makes a new
   draft version and retires nothing until that version is itself live.
7. **An intention is recorded before it acts.** A live plan's selection writes a `plan_intentions` row (the plan
   version, the beliefs it read, the resource) and only then sends the change once through `InfraChanges` over the
   reporter's projects, attributed to the person who turned the plan live. A shadow plan writes the same row with
   `mode=shadow` and sends nothing. A live intention still `pending` after `plans.goal_check_timeout_minutes` is
   handed to a person as `runbook_outcome_unknown`.
8. **The goal is checked, not assumed.** `plans.recheck_delay_seconds` after a sent change, code re-reads the cue
   (a system re-check over the reporter's projects) and compares. `cleared` → the intention succeeds and an internal
   comment says what was done and seen. Anything else (`still`, `worse`, `unknown`, a failed send, a lost answer)
   → `runbook_goal_not_reached` / `runbook_send_failed` / `runbook_outcome_unknown`, an internal comment and a
   `plan.needs_person` notice to the ticket's assignee, its team lead and the person who turned the plan live (who
   always exists, so an unassigned ticket still reaches someone). A success raises `runbook.finished` to the
   assignee. The ticket is never resolved by a plan.
9. **The offline loop drafts; core-api decides.** Like a category's eval run (`CategoryEvalRun`), a `plan_loop_runs`
   row started from Admin runs on a worker: core-api harvests resolved tickets with their handoff
   beliefs and what staff did, splits them by time (newest → holdout, incident and requester groups kept whole,
   simulated tickets only in train and validation), asks ai-engine's drafter (ADR-0012: the only model client) for a
   context from train failures only, sent as beliefs and never ticket text, lints it, replays it, keeps a revision only if validation improves, and stops at `plans.max_rounds` or the
   first round with no improvement. Its output is a draft plan; it never writes a plan's state.
   A start counts as the right fix when a person made it, or when a live plan made it, its goal check read
   `cleared` and no person changed that server again afterwards (a stop that undoes it makes it a false fire); either way the ticket must never have been reopened (the owner's choice, 2026-12-18). A plan's
   start that failed or did not reach its goal is a false fire. Without this, a live version's own fixes
   would leave no true fires for the next version's replay.
10. **Flag on by default** (`runbook_auto`, ADR-0051, the owner's choice). Plans themselves start in `draft`, so the
    flag being on runs nothing until a person has approved, watched and turned live a plan.

## Amendment, 2026-12-22: seven gaps closed

A conformance check found cases the decision above allowed and should not. It changes points 4, 6 and 7:

1. **Fixed guards on the resource, not only on the ticket** (`selection.may_act_on`): the reporter picked it, filed
   about it or named it in the ticket, never a server linked only because the ticket named nothing; no recorded
   fault; its host up. An unread fault or host blocks. They were context predicates, which the loop prunes when
   history holds too few such cases: a history without faults produced a plan that would start a faulted server.
   Replay applies the same guards.
2. **Cues older than `plans.max_cue_age_minutes` start nothing.** A queue that falls behind must not act on a cloud
   that has moved on.
3. **The holdout needs counterexamples**: at least `plans.min_counterexamples` cases a plan with no context would
   have got wrong. Without them an empty context has precision 1.0.
4. **The shadow period needs evidence, not only days**: at least `plans.min_shadow_results` picks on resolved real
   tickets that staff also made, and none that they did not. Staff's own record judges, so nobody has to mark each
   pick. The refusal is `plan_shadow_unproven`.
5. **A false fire on the holdout stays with its conditions**: a later version with the same context, in any order,
   keeps that result instead of a second read. A refusal only for too few cases may be read again as a new
   version, since more tickets are what it lacked.
6. **One live intention per resource at a time**: `Intentions.record` takes a lock on the resource and reads recent
   runs again under it, so two tickets handed off together start a server once.

The cost is reach: tickets that name no server wait for a person, and approval needs a larger history. The owner's
floors (precision 1.0, 5 true fires, 14 days) are unchanged.

The same day, point 7 changed once more: the drafter is also sent the train cases the context got right, each
distinct set of beliefs once with its count (at most `plans.max_successes_shown`), still never a validation or
holdout case and never ticket text. Shown only failures, it refused a trait every correct start had too, and drafted
a plan that never fires (`plan_draft.v2`).

## Amendment, 2026-12-22 (2): the customer's own tick, and only familiar cases

Running every stage of the eval plan found two ways an approved plan could still act wrongly. Decided by the
agent during the owner's overnight run; **the owner has not reviewed these four points yet**.

1. **A plan starts a server only when the person asked for it.** The simulator's live plan started servers for
   people who wrote "make sure nobody starts it", or only asked why it had stopped: every cue looked the same as
   for someone who wanted it back. When the chat has prepared a start of the server and it is still open, the ticket
   form offers "Let support start <name> for me. It may start automatically.", unticked. The tick is kept
   on the turn (`AgentTurn.support_may_start`), only for servers with such a start, and `GoalSpec.requested` makes
   `may_act_on` require it, live and in replay. It ends when the ticket is reopened. The tick only narrows: guards,
   context and coverage still decide.
   - *Not taken:* reading the wish from the text (a model's output would gate a change, against hard rule 7), and
     the prepared start alone (a person who then changes their mind leaves it open; 1 of 3 such chats still
     started the server).
2. **A plan acts only on kinds of value it was approved on.** Approval stores in `Plan.covered`, for each belief,
   the kinds of value at least `plans.min_covered_starts` correct starts had. A resource with any other value
   starts nothing. Without it a danger absent from history was acted on.
3. **Approval also refuses a version that would have been wrong on a training ticket.** The holdout alone can miss
   a rare case the history does hold.
4. **The loop ranks a context by "acts at all", then fewest false fires, then most true fires**, since the
   approval floor accepts no false fire.

The cost is reach. History from before the tick holds no usable start, so a first approval needs new tickets
with the tick. Coverage reads each belief alone, not combinations.

## Amendment, 2026-12-23: a plan looks after itself

Asked by the owner to fill the gaps left in the feature; **the owner has not reviewed these points yet**.

1. **A live plan that keeps failing goes back to watching.** When its newest `plans.max_failures_in_a_row` starts since
   it was turned live all failed, or had their ticket reopened, core-api moves it to `shadow` (`runbook_plan_paused`,
   audited `plan_paused`) and tells the people behind it and the managers (`plan.paused`). A new shadow period starts and
   only picks from it count, so a person turns it live again on new evidence. Before this, a plan whose cloud
   account broke went on failing on every ticket until someone noticed. The periodic sweep checks it too, so reopened
   tickets alone pause a plan. A plan whose person can no longer act is not paused: it waits to be taken over (5).
   - *Not taken:* `retired`, which can't be undone and would throw away conditions that may be right.
2. **A test that only lacked tickets can be run again on the same version** (`PlanEvaluation.needs_tickets`). It
   made no false fire, so running it again teaches nobody how to pass; before, the final test's result stayed
   and the only way on was an identical new version. A final test with a false fire still stands for good.
   A condition no past ticket could prove, because too few show when not to start, counts as a lack of tickets, not as
   a condition to remove.
3. **People are told when watching ends** (`plan.progress`): once when the version is ready to turn live, once when
   it would have made a mistake.
4. **An edit is tried while it is written.** `POST /api/plans/preview` replays the conditions on train and validation
   tickets, stores nothing and never reads the holdout, so editing against it can't tune a plan to its final test.
5. **A live plan can change hands.** When the person it acts for has left or may no longer start servers, every start
   failed and only a new version with its own 14 days could fix it. Another person with both permissions may take it over
   (`POST …/take-over`, audited `plan_taken_over`); while the first person can still act, nobody else can.
6. **A second live plan for the same goal is refused** (`plan_rival_live`). Two that match one ticket already stopped
   each other (`plan_ambiguous`), so turning the second live silently switched both off.
7. **A customer's own change undoes a plan's start too** (point 9 of the decision). It names no ticket, so the replay
   missed it and still counted the start as right. A change to the server that names no ticket, or another one, now
   counts from the goal check until the ticket is resolved; later ones are the customer's normal use.
8. **A plan never starts a server someone turned off.** In the simulated history half of the wrong starts were servers
   stopped on purpose, and for some the ticket's `context.changes` cue already showed the stop, which no condition
   could read. It is a fixed guard (`GoalSpec.safe`): the last successful stop, start or reboot in that cue must not be
   a stop, and an unread cue blocks. A stop older than `enrichment.changes_lookback_minutes` before the ticket is not seen.
   - *Not taken:* a belief for plans to use (a plan could leave it out, and `Plan.covered` of every approved version
     lacks it), and letting the reporter's own stop pass (the cue holds a name, not who the reporter is in the cloud;
     a person handles those).

## Consequences

- Hard rule 7 changes from "a runbook never runs by itself" to "a runbook runs by itself only through a live plan
  whose context holds on verified beliefs, and its goal is checked after".
- The router is untouched: selection happens after handoff, when the cues exist; triage still routes every ticket to
  a team, so a person already owns any ticket a plan acts on.
- A server that should stay `SHUTOFF` (stopped on purpose) is the plan's main false fire. A recent recorded stop blocks it (amendment of 2026-12-23, 8); history catches the rest only
  if staff left such tickets alone; the shadow period is the second check.
- The holdout is small until real tickets accumulate; the floors may refuse every draft for a while. That is the
  intended outcome, not a reason to lower them (hard rule 9).

## Alternatives considered

- **Jev picks a runbook from its "when to use" text.** Rejected by the owner: description-only selection is the
  failure this ADR exists to prevent.
- **A new router branch `auto_runbook`.** The router runs before the cues are read, so it could only act on
  reported beliefs. Selection after handoff reads verified ones and leaves the router pure.
- **Plans changed by pull request.** Reviewed like code, but the owner chose Admin rows; versions, the replay gate
  and the shadow period carry the review instead.
- **A second approver.** The owner chose the floors as the gate instead.
- **Resolve the ticket on success.** A started server is not proof the requester's problem is gone; the team closes.
