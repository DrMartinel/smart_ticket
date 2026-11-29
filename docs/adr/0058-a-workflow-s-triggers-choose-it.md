# ADR-0058: A workflow's triggers choose it at handoff

**Status:** Proposed (2026-11-29). The owner chose the design the same day
(*Owner's answers*); built 2026-11-29 (*As built*).
**Date:** 2026-11-29
**Supersedes:** ADR-0055 decisions 1, 2 and 7 (one ordered list of rules;
the first match wins; the category's workflow as the fallback) and
ADR-0049 part 3 (a category names the workflow its tickets enter)
**Keeps:** ADR-0055 decisions 3 to 6 (chosen once, at handoff; every
selection audited; the way-out and category checks; `workflows:manage` with
a reason)
**Builds on:** ADR-0001 (code decides), ADR-0028 (moves only through the
engine), ADR-0043 (settings are data, live at once), ADR-0045 (URN
permissions)
**Touches:** core-api `apps/lifecycle` (the model, the pure selector, a
service, routes, a migration), `apps/categories` (the workflow column goes),
admin-console Admin › Settings › Workflows (the canvas, the list) and
Categories, the TS types

## Context

ADR-0055 put the choice of a ticket's workflow in two places away from the
workflow itself: an ordered list of rules on the Workflows page ("Which
workflow"), and a workflow picker on each category. To see which tickets
enter a workflow, a workflow admin read both, and the order of a list that
covers every workflow at once.

The workflow editor is a canvas of statuses and transitions, built like an
n8n flow. In n8n a flow starts at its trigger node: what starts the flow is
part of the flow. The owner wants the same here, instead of assigning a
workflow to a category or a rule after it is made.

## Decision

1. **A workflow has triggers.** A trigger (`workflow_triggers`) belongs to
   one workflow and has three keys, each null for "any": `category` (a
   category slug), `branch` (the branch of the ticket's latest routing
   decision, as ADR-0055 defines it) and `priority` (`P1`–`P4`), plus
   `is_active` and who changed it last with their reason. One value per key:
   a workflow that takes P1 or P2 tickets has two triggers. A workflow may
   have none.
2. **The most specific match wins.** At each handoff a pure function
   (`select_workflow` in `apps/lifecycle/domain/selection.py`) takes the
   active triggers that match the ticket and chooses the workflow of the one
   that sets the most keys. No order exists. No match sends a ticket with a
   category to the default workflow, and leaves one without a category where
   it is, as ADR-0055 did.
3. **A tie is refused when it is saved.** A tie is a ticket whose most
   specific matching triggers belong to two workflows. Every create, edit,
   turn-on, turn-off and delete runs `ties` over the active triggers, in the
   same transaction under one lock, and a change that leaves a tie is refused
   (`triggers_tie`) with the tied tickets and workflows. This includes
   turning off or deleting the trigger that broke a tie: change one of the
   tied triggers first. Overlapping triggers on one workflow are not a tie.
4. **The category's workflow goes.** `ticket_categories.workflow` is dropped.
   A migration turns each category's workflow into a trigger on that
   category, and each ADR-0055 rule into a trigger on its workflow. Rule
   order and the rule-before-category precedence don't survive the move, so
   the migration compares, for every ticket the old rules could tell apart,
   where ADR-0055 sent it and where the triggers would, and stops, naming
   each ticket that would move (a tie included). A workflow admin then adds
   the more specific rule the old order implied, and migrates again.
5. **The trigger is drawn on the canvas.** Each workflow's diagram starts
   with a trigger node ("When a ticket is handed off") listing its triggers,
   with dashed edges into the statuses a handed-off ticket enters
   (Auto-routed, Pending review, Escalated). The Workflows list shows what
   each workflow starts on, and keeps the preview.
6. **Routes.** `POST /api/lifecycle/workflows/{id}/triggers`,
   `PATCH` and `DELETE /api/lifecycle/workflows/{id}/triggers/{trigger_id}`
   (`workflows:manage`, a reason on each) and
   `GET /api/lifecycle/triggers/preview` (`workflows:read`); a workflow's
   triggers come with it in `GET /api/lifecycle/workflows[/{id}]`. The
   `/api/lifecycle/workflow-rules` routes are gone. Every route is
   `AgentTier.NONE`.

## How the earlier decisions still hold

- **Code decides.** The selector and the tie check are pure; no model reads
  or proposes a workflow, and the router is unchanged.
- **Moves only through the engine (ADR-0028).** The move is still
  `enter_handoff_workflow`, at the same two handoffs, with the same guards
  and the same `category_workflow_skipped` audit row when it is skipped.
- **Chosen once (ADR-0055 decision 3).** A later change of category or
  priority does not move a ticket; a person or a `change_workflow` action
  still can.

## Consequences

- Which tickets enter a workflow is on that workflow's diagram, and nowhere
  else.
- No hidden order: two workflows can never both claim a ticket at the same
  specificity, so the preview and the canvas always agree with what happens.
- A broad trigger on one workflow and a narrower one on another (network,
  and network P1) is the usual shape; two one-key triggers on different keys
  (network, and P1) need a two-key trigger to say who takes network P1.
- A trigger whose category is later deactivated stays, and matches only
  tickets that still carry that category; it can always be turned off,
  unless that would leave a tie.
- A workflow with triggers can't be deleted until they are.

## Owner's answers (2026-11-29)

1. **Where the choice lives:** a trigger node on each workflow's canvas; the
   "Which workflow" rules table goes.
2. **Two workflows match:** the trigger that sets more keys wins; a true tie
   is refused when it is saved.
3. **The category's workflow picker:** removed; its choices become triggers.
4. **Turning off or deleting a trigger that broke a tie:** refused.

## As built (2026-11-29)

- **Model and selector.** `WorkflowTrigger` (`BaseModel`, UUID) with
  `keys()`, `matches()` and `specificity()`; `select_workflow` and `ties` in
  `domain/selection.py`. `ties` checks every combination of the values the
  triggers name plus one "any other" per key, so it needs no database.
  Within one workflow, equal triggers are chosen by id, so the audit row is
  stable.
- **Service.** `WorkflowTriggers` in `services/triggers.py`; audit events
  `workflow_trigger_created`, `workflow_trigger_changed`,
  `workflow_trigger_deleted`. Refusals: `reason_required`,
  `trigger_not_found` (unknown, or on another workflow), `unknown_category`,
  `branch_never_hands_off`, `workflow_has_no_way_out` (checked when a
  trigger is added or turned on) and `triggers_tie`.
- **Migration.** `lifecycle.0009_workflow_triggers` creates the table,
  copies the rules and the categories' workflows (skipping a category's
  workflow a rule already copied as the same trigger), stops if any ticket's
  workflow would change, and drops `workflow_rules`; `categories.0005` drops
  the column after it. Going back leaves both empty. The preview reports a
  tie between inactive triggers (`tied_workflows`), the only kind that can
  exist.

## Alternatives considered

- **Keep the global order, shown per workflow.** The canvas would show a
  workflow's rules, but which one wins would still depend on rules on other
  workflows' pages.
- **Most specific wins, ties broken by age.** Silent: the workflow admin
  would not see that two workflows claim the same tickets.
- **Refuse any overlap between workflows.** It forbids the useful shape
  (network to one workflow, network P1 to another).
