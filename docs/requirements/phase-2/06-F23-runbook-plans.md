# 6. F23 Runbook plans: a runbook runs when verified beliefs call for it — NEW

Should · Wave 11 · implements
[ADR-0079](../../adr/0079-a-runbook-runs-only-when-a-plan-s-context-holds-on-verified-beliefs.md) (Accepted) ·
supersedes ADR-0072's "never by itself" · builds on [F12](06-F12-runbooks.md) / ADR-0038 (catalog, executors),
[F17](06-F17-infra.md) / ADR-0048, ADR-0074, ADR-0075 (cues, verdicts, re-checks), [F9](06-F9-rollout-control.md) /
ADR-0051 (flags).

**Status:** Accepted, 2026-12-18. The owner decided §k on 2026-12-17..18. Built 2026-12-18 on
`claude/belief-edge-system-arch-1c98c0`; checked live on cloud-sim and in the console, and the drafter's first eval
has run (TODO 48).

## a. Problem & goal

The commonest cloud ticket, "my server is down", is often a server in `SHUTOFF`. The cues already read that at
handoff, and the fix is one Nova `start`. Today a person must read the cue and press the change.

**Goal:** a BDI plan library. A plan says *for goal G, when these verified beliefs hold, run runbook R, and check
G after*. Code selects a plan only when its whole context holds; the LLM never chooses one. An offline loop drafts
and revises plan contexts from resolved tickets; a person approves, watches the plan in shadow, and turns it live.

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
  A[Harvest cases] --> B[Split by time]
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
  because they picked it, filed about it or named it; no recorded fault, host up (an unread one blocks); runbook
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
- **BR-F23-13** In replay a start is the right fix when a person made it, or a live plan made it and its goal
  check read `cleared` and no person changed that server afterwards (the customer's own change, which names no
  ticket, counts until the ticket is resolved), on a ticket never reopened; a plan's start that failed or missed its goal is a false fire.
- **BR-F23-14** A plan acts only on a resource whose every belief has a kind of value (the value, or the range between
  two `plans` bounds) that at least `plans.min_covered_starts` correct starts had when the version was approved
  (`runbook_plans.covered`). A belief added after the approval is not checked; a `by_hand` number need only be read;
  an on-demand cue nobody asked for counts as no problem, one that failed does not (ADR-0081). Approval is also refused when
  the version would have been wrong on a training ticket, or when its right starts agree too rarely on a fact for it ever to act.
- **BR-F23-15** A plan starts a server only when the reporter ticked "Let support start <name> for me" while sending
  the ticket. The chat offers it, unticked, only for a server whose latest prepared start in the conversation is
  still open; core-api keeps only such servers. Reopening the ticket ends it. Replay applies the same rule.
- **BR-F23-16** A live plan whose newest `plans.max_failures_in_a_row` starts all failed, or had their ticket
  reopened, goes back to shadow with a new shadow period; only picks made in it count.
- **BR-F23-17** A final test that made no false fire and only lacked tickets may be run again on the same version;
  any other final test result stands.
- **BR-F23-18** `POST /api/plans/preview` (`runbooks:catalog:manage`) says what a context would have done on train and
  validation tickets and which conditions change too little; it stores nothing and never reads the holdout.
- **BR-F23-19** A person holding `runbooks:execute` and `infra:operate` may take over a live plan whose person can no
  longer act; core-api refuses it otherwise, and refuses a second live plan for the same goal.
- **BR-F23-20** A plan never starts a server someone turned off: the last successful stop, start or reboot in its
  `context.changes` cue is a stop, whoever made it. An unread cue blocks too. Replay applies the same rule.
- **BR-F23-21** `GET /api/plans/readiness` counts, per goal, the holdout tickets that show when a start is right and
  when it is wrong against the floors the test needs. While they fall short, the console offers no test. A test that
  started nothing because no past ticket let a plan start a server is short of tickets, not failed, so the version
  can be tested again (BR-F23-17's rule for more tickets). The offline loop stops with `too_few_cases` when no train
  ticket allows a start, and saves no draft.
- **BR-F23-22** A finished loop run saves no version of a plan that exists. A person holding `runbooks:catalog:manage` uses its
  suggestion, once, as a new draft, or keeps their own conditions; the run records who chose what. It can't be used
  before it finishes (`plan_loop_not_done`), without a suggestion (`plan_no_suggestion`), or once the plan has a newer
  version (`plan_changed`). No run reads or shows a holdout score (ADR-0082).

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
- `agent_turns.support_may_start` JSON: the servers the person let support start with the turn's ticket.
- `tickets.is_simulated`, set by `shift_sim_time` on the tickets a simulated day wrote.
- `ExecutorKind.INFRA`; seed runbook `RB-START-SERVER` (`{"change": "start"}`, unapproved) and plan
  `start_stopped_server` v1 in `draft`.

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
is watching). It leads with what the plan is doing now, why, and at most one main button; then the stage bar the tags'
Eval & Improve tab uses (`StageBar`): Collect tickets, Test, Watch, Live, and how far it is in counts; then the rule in
words, as When, Only if and Then, with Change conditions. A live plan shows how its starts went and Stop. Other
versions, Test history and the guide are at the bottom of the card. In the Test stage the main button is Test and improve: one run
scores the conditions and looks for better ones, then the card shows only what changed and both scores, with Use it and run
final test, or Keep mine. The final test is the approve route; without the right to it the card says to ask a technician
(ADR-0082). Off the Test stage, Test and improve is at the bottom of the card. A condition's value says what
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

The router, triage and the manual Run path are unchanged. Cue collection gains one on-commit hook after a handoff
run. `RunbookExecution` gains nothing; a plan's change is recorded as an intention and an `infra_change` audit row.

## j. Acceptance criteria

- A shadow plan sends nothing; a draft or approved plan is never selected.
- A context predicate naming a non-belief, a literal number or an id is refused at save and in the loop.
- A failed guard, an ambiguous selection or a lost answer never ends in "assume it's fine".
- Approval with holdout precision below the floor is refused and the evaluation stored.
- `apps/plans/tests/test_safety.py` passes: nothing in it starts a server, approves a plan or turns one live.

## k. Open questions (decided)

1. First goal: `server_running` only. 2. Access requests: out, no entitlement rules. 3. Plans live as Admin rows.
4. Approver: `runbooks:execute`; the loop's starter may approve. 5. Floors: precision 1.0, 3 rounds, 5 tickets.
6. Shadow 14 days, then a person turns live. 7. Simulated tickets in train/validation only. Accepted additions:
safety guards never pruned; time split with grouping; holdout read once. `runbook_auto` starts on (ADR-0051).

## n. Build order

1. Domain: beliefs, predicates, lint, selection, goals (pure, tested). 2. Models and migrations, seeds, flag.
3. Services: consider, intention, send, check goal, notifications. 4. History and replay, approve gate.
5. Routes. 6. The loop run and ai-engine's drafter. 7. Admin console page (Admin → Settings → Runbooks › a runbook).
