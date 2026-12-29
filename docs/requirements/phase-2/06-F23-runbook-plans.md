# 6. F23 Runbook plans: a runbook runs when verified beliefs call for it — NEW

Should · Wave 11 · implements
[ADR-0079](../../adr/0079-a-runbook-runs-only-when-a-plan-s-context-holds-on-verified-beliefs.md) (Accepted) ·
supersedes ADR-0072's "never by itself" · builds on [F12](06-F12-runbooks.md) / ADR-0038 (catalog, executors),
[F17](06-F17-infra.md) / ADR-0048, ADR-0074, ADR-0075 (cues, verdicts, re-checks), [F9](06-F9-rollout-control.md) /
ADR-0051 (flags).

**Status:** Withdrawn, 2026-12-29: runbook plans were removed ([ADR-0086](../../adr/0086-runbook-plans-are-removed.md)).
This page is kept as the record of what was built; none of it describes the code now.

Before that: Accepted, 2026-12-18. The owner decided §k on 2026-12-17..18. Built 2026-12-18 on
`claude/belief-edge-system-arch-1c98c0`; checked live on cloud-sim and in the console, and the drafter's first eval
has run (TODO 48).

**Accepted change, built 2026-12-25:** [ADR-0083](../../adr/0083-a-plan-is-drafted-from-the-tickets-its-runbook-ran-on.md)
(2026-12-24). Text marked *(ADR-0083)* describes the change. Unit-tested; not yet
checked in a browser or run on real tickets.

## a. Problem & goal

The commonest cloud ticket, "my server is down", is often a server in `SHUTOFF`. The cues already read that at
handoff, and the fix is one Nova `start`. Without a plan a person must read the cue and press the change.

**Goal:** a BDI plan library. A plan says *for goal G, when these verified beliefs hold, run runbook R, and check
G after*. Code selects a plan only when its whole context holds; the LLM never chooses one. An offline loop drafts
and revises a runbook's plan from the resolved tickets staff ran that runbook on *(ADR-0083)*; a person approves, watches the
plan in shadow, and turns it live. A live plan then runs the runbook at hand-off, asking nobody.

## b. Process flow

```mermaid
flowchart TD
  H[Handoff] --> C[Cue run done]
  C --> G{Safety guards}
  G -- fail --> N[No intention]
  G -- pass --> S{select plans}
  S -- none / ambiguous --> N
  S -- shadow plan --> SH[Intention: shadow]
  S -- live plan --> I[Intention: live]
  I --> X[Send change once]
  X -- refused / lost --> F[Comment + notify]
  X -- sent --> R[Re-read cue]
  R -- cleared --> OK[Succeeded + comment]
  R -- other --> F
```

Offline:

```mermaid
flowchart LR
  R[Staff run runbook] --> Q{Enough runs?}
  Q -- no --> R
  Q -- yes, person asks --> A[Harvest its tickets]
  A --> B[Split by time]
  B --> D[Draft context]
  D --> L[Lint]
  L --> P[Replay train/val]
  P -- better --> D
  P -- cap / no gain --> O[Draft plan]
  O --> AP[Approve: holdout replay]
  AP --> SW[Shadow 14 days]
  SW --> LV[Person turns live]
```

## c. State changes

- `runbook_plans.state`: `draft → approved → shadow → live → retired`. `approved` is a passing replay recorded;
  approving moves straight on to `shadow` (`shadow_started_at`).
- `plan_intentions.state`: `shadow` (terminal) · `pending → sent → succeeded | goal_not_reached` ·
  `pending → send_failed | outcome_unknown`.

## d. Use cases

1. **UC-F23-01** A ticket about a stopped server is handed off; the cue reads `SHUTOFF`; the live plan
   `start_stopped_server` starts it; the re-read shows `ACTIVE`; the ticket gets an internal note.
2. **UC-F23-02** Same, but the server goes back to `SHUTOFF`: `runbook_goal_not_reached`, the assignee is told.
3. **UC-F23-03** A plan in shadow records "would have started srv-x" and sends nothing.
4. **UC-F23-04** An engineer runs the offline loop, gets a draft, approves it in Admin; core-api replays it on the
   holdout and refuses (precision 0.92).
5. **UC-F23-05** A manager edits a live plan's context: a new draft version is made; the live version keeps running
   until the new one is live.
6. **UC-F23-06** *(ADR-0083)* Staff run `RB-START-SERVER` from tickets. Once enough of those tickets are resolved, the
   runbook's page offers a plan; a manager presses "Draft a plan from these tickets" and gets version 1 as a draft.
7. **UC-F23-07** *(ADR-0083)* A ticket reports a server its owner turned off nine days earlier: no plan starts it, a person
   handles it.

## e. Business rules

- **BR-F23-01** Beliefs are verified only: handoff cue evidence and verdicts, the resource's linked project, the
  ticket's incident link and status, plan run history. No `proposed_*`, category, signal or description, and no
  console text, which the customer's server writes. Beside the verdicts they hold CPU and memory (highest, latest),
  minutes since the server's state changed, and how many alerts and recent tickets there are (ADR-0081). A cue not read in full is no fact.
- **BR-F23-02** Goals are a closed enum with a success condition in code. Only `server_running` exists.
- **BR-F23-03** A context predicate is `{belief, op, value}`: `belief` from `BELIEFS`, `op` from `OPS`, `value` an
  enum member allowed for that belief, `{"threshold": "<plans key>"}`, or a limit a person typed, `{"number": n}`
  (a share from 0 to 1; a count or minutes a whole number from 0). Measures take `lte` and `gte`, counts also `eq`.
  Lint refuses any other shape, bare numbers, ids, names, IP addresses, dates and free strings (ADR-0081).
- **BR-F23-04** Safety guards are code, not plan rows: flag live; ticket handed off, open, not held by security, no
  incident; cue run `done` and read within `plans.max_cue_age_minutes`; resource linked from the reporter's projects
  because they picked it, filed about it or named it; no recorded fault, host up (an unread one blocks); not turned off
  by someone (BR-F23-20); the ticket's first hand-off (BR-F23-15); runbook
  runnable; no live intention on that resource within `plans.recent_run_minutes`, read again under a lock when the
  intention is written.
- **BR-F23-05** Two applicable plans → none (`plan_ambiguous`).
- **BR-F23-06** Approval needs `runbooks:execute` and a replay by core-api: false-fire precision ≥
  `plans.min_precision` on validation and holdout, at least `plans.min_true_fires` true fires and
  `plans.min_counterexamples` cases where starting was wrong on the holdout, every predicate changing ≥
  `plans.min_predicate_impact` cases. The holdout replay is stored once per version (BR-F23-17), and conditions with a holdout
  false fire keep that result in later versions.
- **BR-F23-07** Approval puts the plan in shadow; a person with `runbooks:execute` turns it live no sooner than
  `plans.shadow_days` later, once at least `plans.min_shadow_results` of its picks on resolved real tickets matched
  what staff did and none did not.
- **BR-F23-08** Changing a plan's context or runbook makes a new `draft` version; the old version keeps its state.
- **BR-F23-09** A live intention is written before the change is sent; the change goes once through
  `InfraChanges` over the reporter's projects, attributed to the person who turned the plan live.
- **BR-F23-10** After `plans.recheck_delay_seconds` the cue is re-read; only `cleared` succeeds.
- **BR-F23-11** A plan never resolves or moves a ticket.
- **BR-F23-12** The offline loop splits by time (newest `holdout_fraction` → holdout), keeps a mass incident's or a
  requester's cases in one split, puts simulated cases only in train/validation, feeds the reviser train cases
  only, stops at `plans.max_rounds` or the first round without validation gain. The drafter types no limit and is
  not shown the facts marked `by_hand`; conditions holding either, or "exactly", stay as the person wrote them (ADR-0081). When they fill the plan it stops with
  `no_room`. A run no worker picked up within `plans.loop_late_minutes` shows as late; one older than
  `plans.loop_timeout_minutes` is failed, by the sweep or when a worker reaches it, and never run.
- **BR-F23-13** In replay a start is the right fix when a person made it by running the plan's runbook and the run
  succeeded *(ADR-0083)*, or a live plan made it and its goal
  check read `cleared` and no person changed that server afterwards (the customer's own change, which names no
  ticket, counts until the ticket is resolved), on a ticket never reopened; a plan's start that failed or missed its goal is a false fire.
  A ticket whose server was started without the runbook, for the ticket or for anything else while it was open, is left out of
  the replay and of the shadow record *(ADR-0083)*.
- **BR-F23-14** A plan acts only on a resource whose every belief has a kind of value (the value, or the range between
  two `plans` bounds) that at least `plans.min_covered_starts` correct starts had when the version was approved
  (`runbook_plans.covered`). A belief added after the approval is not checked; a `by_hand` number need only be read;
  an on-demand cue nobody asked for counts as no problem, one that failed does not (ADR-0081). Approval is also refused when
  the version would have been wrong on a training ticket, or when its right starts agree too rarely on a fact for it ever to act.
- **BR-F23-15** *(ADR-0083)* A live plan runs only after the cue run of the ticket's first hand-off. A reopened ticket, a
  second hand-off and a re-check start nothing. The customer is not asked: the tick "Let support start <name> for me"
  is removed from the chat, the guards and the replay.
- **BR-F23-16** A live plan whose newest `plans.max_failures_in_a_row` starts all failed, or had their ticket
  reopened, goes back to shadow with a new shadow period; only picks made in it count.
- **BR-F23-17** A final test that made no false fire and only lacked tickets may be run again on the same version;
  any other final test result stands.
- **BR-F23-18** `POST /api/plans/preview` (`runbooks:catalog:manage`) says what a context would have done on train and
  validation tickets and which conditions change too little; it stores nothing and never reads the holdout.
- **BR-F23-19** A person holding `runbooks:execute` and `infra:operate` may take over a live plan whose person can no
  longer act; core-api refuses it otherwise, and refuses a second live plan for the same goal.
- **BR-F23-20** *(ADR-0083)* A plan never starts a server someone turned off: the last successful stop, start or reboot
  in its `server.power` cue, which looks back `plans.stop_lookback_days`, is a stop, whoever made it. A missing cue, a
  failed read, or one cut short before it found a power change blocks too; a full read that found none does not. Replay applies the same rule.
- **BR-F23-21** `GET /api/plans/readiness` counts, per goal, the holdout tickets that show when a start is right and
  when it is wrong against the floors the test needs. While they fall short, the console offers no test. A test that
  started nothing because no past ticket let a plan start a server is short of tickets, not failed, so the version
  can be tested again (BR-F23-17's rule for more tickets). The offline loop stops with `too_few_cases` when no train
  ticket allows a start, and saves no draft.
- **BR-F23-22** A finished loop run saves no version of a plan that exists. A person holding `runbooks:catalog:manage` uses its
  suggestion, once, as a new draft, or keeps their own conditions; the run records who chose what. It can't be used
  before it finishes (`plan_loop_not_done`), without a suggestion (`plan_no_suggestion`), or once the plan has a newer
  version (`plan_changed`). No run reads or shows a holdout score (ADR-0082).
- **BR-F23-23** *(ADR-0083)* Staff holding `runbooks:execute` and `infra:operate` run a cloud runbook from a ticket on one
  server its hand-off cues linked. The change is sent once, as that person; a lost answer ends `unknown` and is not sent again.
- **BR-F23-24** *(ADR-0083)* A runbook that has a goal and no plan offers one once `plans.min_runs_to_draft` of its runs on
  real tickets count as the right fix (BR-F23-13). Below that its page shows the count. A person holding
  `runbooks:catalog:manage` asks for the draft (`POST /api/plans/loops/draft`; `plan_few_runs` below the count); the loop starts from no conditions, writes version 1 and records the tickets it learned from. One
  short of tickets, or that the drafter never answered, saves nothing.
- **BR-F23-25** *(ADR-0083)* No plan is seeded. Versions in `shadow` or `live` when the tick is removed are retired: they were
  approved on ticked tickets only.

## f. Functional requirements

- **FR-F23-001** `Plans.consider(cue_run)` on the `infra` queue after a handoff cue run finishes.
- **FR-F23-002** `Plans.check_goal(intention)` scheduled after a sent change.
- **FR-F23-003** Admin routes to list, create, change, approve, turn live and retire plans, and list intentions.
- **FR-F23-004** `PlanLoops.start` / `execute`: a `plan_loop_runs` row run on a worker, like a category eval run;
  ai-engine's `POST /v1/plans/draft` proposes each revision from the train cases the context got right and wrong, sent as beliefs only.
- **FR-F23-005** The loop's best context becomes the plan's next draft version when a person uses it (`PlanLoops.choose`); it never changes a state.

## g. Data changes

- `runbook_plans`: `code`, `version`, `goal`, `runbook` FK, `context` JSON, `state`, `reason`, `drafted_by`, `covered` JSON,
  `approved_by/at`, `shadow_started_at`, `made_live_by/at`, `retired_at`, `created_at`; unique (`code`, `version`).
- `plan_evaluations`: `plan` FK, `split`, `cases`, `positives`, `fires`, `false_fires`, `misses`, `precision`,
  `impacts` JSON, `passed`, `created_by`, `created_at`.
- `plan_intentions`: `ticket`, `plan`, `cue_run`, `resource_id`, `project_id`, `mode`, `state`, `beliefs` JSON,
  `recheck_run` FK null, `reason_code`, `detail`, timestamps.
- `plan_loop_runs`: `code`, `goal`, `runbook`, `base_context`, `requested_by`, `state`, `stop`, `dataset_counts`,
  `rounds` (stored as they are made), `best_context`, `base_plan` FK null, `result_plan`, `choice` (`used`, `kept` or empty),
  `chosen_by`, `chosen_at`, `error`, timestamps.
- `agent_turns.support_may_start` is dropped *(ADR-0083)*.
- `plan_loop_runs.source_tickets` JSON, default empty: the tickets whose runs a draft learned from *(ADR-0083)*.
- `ticket_cues`: a `server.power` template, read at hand-off for each linked server *(ADR-0083)*.
- `thresholds.yaml` `plans:` *(ADR-0083)*: `min_runs_to_draft` 25 🔧 (the newest fifth is the holdout, which needs 5 right
  starts) and `stop_lookback_days` 30 🔧.
- `tickets.is_simulated`, set by `shift_sim_time` on the tickets a simulated day wrote.
- Seed runbook `RB-REBOOT-SERVER` (`{"change": "hard_reboot"}`, unapproved) with the goal `server_recovered`: a server in
  `ERROR` whose host is up and that nobody stopped (ADR-0084).
- `ExecutorKind.INFRA`; seed runbook `RB-START-SERVER` (`{"change": "start"}`, unapproved). The seeded plan
  `start_stopped_server` v1 is deleted if nobody tested or changed it *(ADR-0083)*.

## h. API changes, tasks, events

### h.1 Routes

| Method path | Permission | Agent tier |
|---|---|---|
| `GET /api/plans` | `runbooks:catalog:read` | NONE |
| `POST /api/plans` | `runbooks:catalog:manage` | NONE |
| `POST /api/plans/{code}/versions` | `runbooks:catalog:manage` | NONE |
| `POST /api/plans/{code}/versions/{v}/approve` | `runbooks:execute` | NONE |
| `POST /api/plans/{code}/versions/{v}/live` | `runbooks:execute` (and `infra:operate`, checked by the service) | NONE |
| `POST /api/plans/{code}/versions/{v}/retire` | `runbooks:execute` | NONE |
| `GET /api/plans/intentions` | `runbooks:catalog:read` | NONE |
| `GET /api/plans/catalog` | `runbooks:catalog:read` | NONE |
| `GET /api/plans/readiness` | `runbooks:catalog:read` | NONE |
| `POST /api/plans/loops` | `runbooks:catalog:manage` | NONE |
| `POST /api/plans/loops/{run_id}/choose` | `runbooks:catalog:manage` | NONE |
| `GET /api/plans/loops`, `GET /api/plans/loops/{run_id}` | `runbooks:catalog:read` | NONE |

`GET /api/plans` also carries, for the console, a watching version's `record` (tickets it matched staff on, tickets
it was wrong on, how many are needed) and `blockers` (what `make_live` would refuse it for), and every version's
`results` since it went live. `GET /api/plans/catalog` says whether `runbook_auto` is on (`automation_on`).

**One place for a runbook** (Admin → Settings → Runbooks): the main page is a report, read
from `GET /api/reports/runbooks` for 7, 30 or 90 days, with a CSV twin. It leads with the one thing to know (fixes that
wait, a plan ready to go live, runs that mostly fail, fixes still made by hand), then four figures beside the period
before (runs, share that worked, fixes by hand, waiting for you), the waiting runs with their tickets, and a chart of
who fixes the tickets: by hand, staff running a runbook, or a runbook by itself. A row per runbook follows, with its
state, runs, fixes by hand, last run and automation stage, and one Details button. A fix by hand is a person's finished
cloud change on a ticket that a cloud runbook also makes (`infra_change` audit rows); the other runbooks' are not
tracked, and the page says so. A run waits when it failed or lost its answer, nobody settled it, nothing ran after it (for a plan's start, no person's change on that server either) and
its ticket is open; only tickets the reader may open are listed. Details opens the runbook in a panel on the right, as a ticket opens from Work (`SidePanel`,
`?runbook={code}`), with the list still there to switch between runbooks; the panel opens as a page too. Runs are staff's executions plus live plans' starts, never what a plan only watched. The panel and
the page (`/admin/settings/runbooks/{code}`) are one view (`RunbookView`): it turns the runbook on and holds its settings, with the technical ones folded; a runbook with
a plan also gets the tabs Automation and Activity. `/admin/settings/plans` redirects to the list. Automation
shows one card per plan, for its live version and the one furthest along to live (never a newer draft over a version that
is watching). It leads with what the plan is doing now and at most one main button, beside the step it is at ("Step 4 of 5"), which
opens the stage bar the tags' Eval & Improve tab uses (`StageBar`): Collect tickets, Draft, Test, Watch, Go live (a runbook
with no plan yet shows the bar itself, at Collect tickets or Draft). Under it a picture shows what the plan does in four
boxes: the report, the checks, the start (dashed until it acts) and the check afterwards; the box where something went
wrong is red. The checks, its own conditions and the fixed ones, open on a press. Then come the counts and the newest
tickets: while it watches, what staff did about each server it picked (`PlanOut.picks`, judged as the shadow record judges
them, so a ticket it left alone is not listed); once live, how each start went. A live plan has Stop. Change conditions,
Test and improve, Test history, the guide and other versions are under More. In the Test stage the main button is Test and improve: one run
scores the conditions and looks for better ones, then the card shows only what changed and both scores, with Use it and run
final test, or Keep mine. The final test is the approve route; without the right to it the card says to ask a technician
(ADR-0082). Off the Test stage, Test and improve is under More. A condition's value says what
it means for its fact ("all running, no open incident"), never a bare verdict, and only values core-api can give are
offered; the form says which period a fact covers and whether only some tickets read it, from the catalog's
`lookback_minutes` and `on_demand`. The conditions form shows, while it is edited, what the conditions would have done on past
tickets and which change nothing; saving it leaves the card ready for Test and improve. The guide "Runbook plans" (`lib/tours.ts`) plays
one sample plan from draft to live on sample data; the page offers it to anyone who has not taken it.

### h.2 Refusal codes

`plan_not_found`, `plan_context_invalid`, `plan_not_draft`, `plan_not_shadow`, `plan_shadow_too_short`,
`plan_shadow_unproven`, `plan_replay_failed`, `plan_reason_required`, `plan_loop_not_done`, `plan_no_suggestion`, `plan_changed`.

### h.3 Celery, events, notifications

`plans.consider`, `plans.check_goal` and `infra.plan_recheck_cues` on the `infra` queue; `plans.goal_sweep` on beat;
`plans.run_loop` on the default queue. A success raises `runbook.finished` (the assignee), anything else
`plan.needs_person` (also the team lead and the person who turned the plan live), each with an internal system comment. `ReasonCode`: `runbook_goal_not_reached`, `runbook_send_failed`,
`runbook_outcome_unknown`, `plan_ambiguous`, `runbook_plan_paused`. A plan's own news goes to the people who
drafted, approved and turned it live: `plan.paused` (also the managers) and `plan.progress`.

## i. Impact on existing behaviour

The router and triage are unchanged. The manual Run path also takes cloud runbooks *(ADR-0083)*; before, it refused them
(`runbook_plan_only`). Cue collection gains one on-commit hook after a handoff
run. `RunbookExecution` gains no field; a plan's change is recorded as an intention and an `infra_change` audit row.

## j. Acceptance criteria

- A shadow plan sends nothing; a draft or approved plan is never selected.
- A context predicate naming a non-belief, a literal number or an id is refused at save and in the loop.
- A failed guard, an ambiguous selection or a lost answer never ends in "assume it's fine".
- Approval with holdout precision below the floor is refused and the evaluation stored.
- *(ADR-0083)* A staff run of the runbook on a resolved ticket is a case the loop learns from; the same start made from the
  cloud page is not.
- *(ADR-0083)* Nothing starts on a reopened ticket, on a second hand-off, or on a server whose last power change in the
  period is a stop or could not be read.
- `apps/plans/tests/test_safety.py` passes: nothing in it starts a server, approves a plan or turns one live.

## k. Open questions (decided)

1. First goal: `server_running` only. 2. Access requests: out, no entitlement rules. 3. Plans live as Admin rows.
4. Approver: `runbooks:execute`; the loop's starter may approve. 5. Floors: precision 1.0, 3 rounds, 5 tickets.
6. Shadow 14 days, then a person turns live. 7. Simulated tickets in train/validation only. Accepted additions:
safety guards never pruned; time split with grouping; holdout read once. `runbook_auto` starts on (ADR-0051).
Decided 2026-12-24 (ADR-0083): plans come from the tickets their runbook ran on; a live plan runs at hand-off without asking;
only runbook runs count as history, never a start made from the cloud page.

25 runs and 30 days (`plans.min_runs_to_draft`, `plans.stop_lookback_days`) are assumptions, not measured.

## n. Build order

ADR-0083, all built by 2026-12-25: (a) staff runs of cloud runbooks (built 2026-12-24); (b) the `server.power` cue and its guard; (c) the first hand-off guard, then the tick's
removal and the retirement of old versions, in one change; (d) history from executions; (e) the offer on the runbook's page, and the seed's removal.
The first build's order:

1. Domain: beliefs, predicates, lint, selection, goals (pure, tested). 2. Models and migrations, seeds, flag.
3. Services: consider, intention, send, check goal, notifications. 4. History and replay, approve gate.
5. Routes. 6. The loop run and ai-engine's drafter. 7. Admin console page (Admin → Settings → Runbooks › a runbook).
