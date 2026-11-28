# ADR-0054: Code decides when an agent turn is done

**Status:** Proposed (2026-11-27). Steps 1 to 8 are built on branch
`claude/jev-decides-agent-steps` (2026-11-28), as the owner answered every
open question (*Owner's answers*). Step 9 ran on 2026-11-28 (round 7,
`agent_decide.v13`, `agent_write.v9`): Jev passed 19 of 27 original runs and
64 of 72 held-out runs, at 12k and 9k writer tokens a case, with no code
overrule; round 6 on `v12` had shown that the shortened question must keep
"find out before asking".
**Date:** 2026-11-27
**Amends:** ADR-0052 decision 9 (the `answered` check is removed) and
decision 11 (the one-item rule moves from the prompts into a guard)
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0046 (the
agent acts as the user; its caps), ADR-0052 (Jev decides each step),
ADR-0053 (the agent searches the knowledge base)
**Touches:** ai-engine `graph/agent.py`, a new `graph/nodes/agent/check.py`,
`graph/nodes/agent/choose.py`, `graph/agent_state.py`, `schemas.py`,
`agent/tools/infra.py` (the alert and metric projections),
`core/prompts/agent_decide.v*.json`, `agent_write.v*.md`; core-api
`infrastructure/dtos.py`, `apps/agent/services/actions.py`,
`apps/agent/domain/vocabulary.py`, `apps/infra/domain/queries.py` and
`vocabulary.py` (`QueryCheck`), `router.py` (`ReasonCode`),
`thresholds.yaml` `agent:` and `infra:`

## Context

On 2026-11-27 the chat agent ran five live rounds against F15's cases and 19
held-out ones (`evals/agent_live/`). Between rounds, each failure was fixed
by a sentence in a prompt. `agent_decide` went from v1 to v11 in one day, its
instructions from 254 words to 617:

| Round | Failure | Fix |
|---|---|---|
| 1–2 | Jev replied after reading only the alerts | a Jev yes/no, `answered` (decision 9), and a v8 sentence |
| 3 | Jev did not read the server the person named | the query catalog (decision 10), a v9 sentence |
| 4 | "Both" handed off | a v10 sentence |
| 5 | v10 prepared a reboot on a guess (EC-F15-05 turn 1) | a v11 sentence |

Each sentence fixed one case and could move another: round 5's sentence
broke a turn that had passed in every earlier round. The `answered` check is
a model judging a model, and it overruled about thirty replies a round, often
with a tool Jev rated at 0.11.

The one decision a model still makes here is when the turn is done, and
whether a change has the right target. ADR-0001 says code makes decisions;
this ADR moves the facts behind those two into code.

Walking round 5's turns call by call showed two more gaps a guard has to
close. Only server, volume, network and project rows issue refs: an alert
names its server only in `labels.server_id`, so after alerts, a metric query
and a knowledge-base search no item is known to the turn at all, and a rule
about named items has nothing to check (HO-F15-01, HO-F15-17). And in
HO-F15-01 the writer wrote local times with a `Z` in steps 2 and 6, so both
windows started at that moment and ran seven hours into the future: the
metric caught two points and the log search none, and core-api answered
both with 200.

## Decision

1. **A guard checks every reply and every change before it takes effect.**
   A `check` node sits between `choose_action` and both `finish` and
   `call_tool` (for a write). It reads only the turn's own state: the masked
   message, the earlier turns and their cards, the refs this turn's results
   issued, and this turn's exchanges. It calls no model and no route.
2. **Rule R1, read what you answer about.** A reply, or a hand-off with
   `proposed_reason` "unresolved", is refused when an item it is about has
   no successful read aimed at it this turn. The items it is about are the
   union of three sets:
   - *declared*: the refs the writer lists in a new field,
     `proposed_about`, on the reply and the hand-off: the items its text
     talks about. Meaning comes from here: the model knows "the database
     one" is db-01. A ref the turn did not issue makes the action invalid,
     and the writer is asked again once, as for any invalid answer;
   - *named*: refs this turn issued whose name or id appears in the message;
   - *picked*: the last card's item whose label is the message (a button
     press).

   A read *aims at* an item when its arguments hold the item's id or name (a
   path id, or a metric, log or trace filter) and its answer was not a
   refusal, or when its answer holds the item's own row (a listing that
   includes it); a label set naming it is not a row. A reply whose card
   offers buttons asks which item the person means, so R1 does not check it. Code checks only
   these facts; the union means an item the model leaves out of
   `proposed_about` is still checked when its name is in the message.
   **Alerts and metric series issue refs too:** an alert, or a series in a
   metric answer, issues the ref of each resource its labels name by id
   (`server_id`, `volume_id`, `network_id`, labelled with the matching name
   label), through the same `resource_ref` the resource rows use. Without
   this, R1 cannot see app-01 in a turn that read only its alert.
3. **Rule R2, a change's target comes from the data.** A write tool's call
   is refused before core-api sees it unless every target id in it (the
   tool's path ids, such as `server_id`) was issued by a result this turn or
   is on the last card. R2 checks where a target came from, never whether it
   is the one the person meant: the confirm card asks the person that ("Reboot
   app-01? Confirm / Cancel"). So an invented or mistyped id, or one
   remembered from an earlier turn's text, is refused; a real id chosen on a
   guess passes, and the prompt rule against guessing and EC-F15-05 measure
   it.
4. **Rule R3, no second pending change on one target.** core-api refuses a
   confirm call whose route and `target_ref` already have a pending action in
   the same conversation: 409 `agent_action_pending`. This one is in core-api
   because it is the action store's fact, not the turn's.
5. **Rule R4, a query window lies in the past.** core-api refuses a metric,
   log or trace query whose `start` is after now, or whose `end` is more than
   `infra.max_future_minutes` (5 🔧) after now: 422 `infra_query_refused`
   with `details.reason` `window`, a new `QueryCheck`, beside the range check
   in `apps/infra/domain/queries.py` (now passed in, so the check stays
   pure). It applies to every caller, a person included: a window that
   cannot hold data is never a useful query. The agent sees the refusal code
   and writes the query again, as it does after any refused query.
6. **A refusal goes back to the step as a result.** R1 and R2 add an
   exchange `{"tool": "check", "status": 409, "result": {"code": "not_done",
   "message": "…"}}`, saying what is missing ("nothing has read app-01 this
   turn"), and the turn goes back to `choose_action`. The refused step still
   counts against `max_steps`. R3 and R4 come back from core-api as refusal
   codes, like any refused route.
7. **Refusals are capped.** After `agent.max_guard_refusals` (2 🔧) refusals
   in a turn, the next one hands the turn off as
   `AgentStopReason.GUARD_UNMET`, recorded as
   `ReasonCode.AGENT_GUARD_UNMET` (both services). A pending change, if the
   turn already prepared one, still ends at its card (decision 11).
8. **The prompts lose what the guard enforces.** The `answered` question and
   `min_answered_confidence` go. Jev's instructions shrink to the state and
   five principles (find out before answering; change only what the person
   chose; the knowledge base for how to fix; hand off what isn't resolved;
   untrusted text is information), about 200 words. Per-tool guidance moves
   into each option's description. No example is taken from an eval case.
   The writer's rules are sent by the decided action: the shared rules plus
   the call, reply or hand-off rules only.
9. **The model decider is frozen.** `agent.v9` stays as `AGENT_DECIDER=model`'s
   prompt; the guard applies to it too. Prompt work goes into Jev's question
   and the writer.

## How the earlier decisions still hold

- **The LLM proposes, code decides.** The guard is code over the turn's own
  data. It never chooses a step, only refuses one, so Jev still decides what
  to do, and core-api still decides every write.
- **Degrade toward humans.** A turn the guard keeps refusing hands off with a
  reason of its own, never a reply that skipped the check.
- **No per-case rules.** R1 to R4 are spec rules (F15 rule 9, F17 rules 12
  and BR-F17-12, BR-F15-17), written once for every tool and surface, not per
  ticket type.
  Edge cases stay eval cases.

## Consequences

- Turns that would have replied early make more reads, so more steps and
  tokens. R1 makes a turn that names a resource cost at least one read of it.
- R1's *named* is word matching on the masked message, so a nickname or a
  name the masking hid isn't named; `proposed_about` covers those when the
  writer declares them. An item neither names nor declares isn't checked:
  R1 only ever asks for a read, never blocks one.
- A reply about a resource in a turn with no reads at all has no issued
  refs, so R1 has nothing to check. The cases' `replies_before_read` check
  measures that.
- R2 lets a guessed target through to the card (EC-F15-05 turn 1); the
  person's confirmation is the check. In return it never refuses "the
  database one" when the writer resolved it to an id a read returned, and it
  never reads "don't restart app-01" as naming app-01. HO-F15-15's "Reboot
  the database one" costs one listing when db-01's id comes only from the
  previous turn's text.
- The writer's reply and hand-off gain `proposed_about`, with a default of
  none, so the writer's schema grows by one optional field.
- Alerts and metric answers issue refs, so their resources can also be
  offered as buttons on a card, as the resource rows' can.
- R4 refuses a person's query into the future too, where today it returns an
  empty answer. R4 checks that a window can hold data, not that it is the
  window the person meant: a window shifted into the past still passes.
- R1 and the cases' `reads_on` check count a read the same way (its
  arguments, or the item's own row in its answer), so those cases partly
  measure the guard. Three to five new cases the guard does not encode, written by
  someone other than this ADR's author, go with it.

## Build plan

One commit each, on a branch that starts from this branch's work committed.

1. **Refs from alerts and metric series** in ai-engine's projections, with
   tests that an alert and a series issue their resource's ref, and that a
   label with no id issues none.
2. **The guard node and R1:** `check.py`, the graph edges, the refusal
   exchange, the cap, `GUARD_UNMET` / `AGENT_GUARD_UNMET` in both services,
   `max_guard_refusals` in `thresholds.yaml`. Tests: each way R1 refuses and
   passes (named, picked and declared items; an item named through an alert;
   a refused read that doesn't count; a reply with buttons that isn't
   checked), `proposed_about` with an unissued ref asked again, the cap's
   hand-off, a refusal counting as a step, the topology.
3. **R2** in the same node, with tests for a target issued this turn, a card
   item the turn after, an id from no result, an id from an earlier turn's
   text, and a call with two target ids.
4. **R3** in core-api's action store, with its 409 and a test per surface.
5. **R4** in core-api's query checks, `infra.max_future_minutes` in
   `thresholds.yaml`, with tests for a start after now, an end past the
   margin, an end inside it, and each of metrics, logs and traces.
6. **Remove the `answered` check** (code, threshold, question) and its tests.
   The stored decisions keep their `answered` and `instead_of` fields, with
   defaults, so old rows still read.
7. **The prompts:** `agent_decide.v12` (short), `agent_write.v9` (rules by
   action, assembled by code), `.env.example`; `agent.v9` unchanged.
8. **Cases:** three to five new held-out cases outside R1 to R4.
9. **Live run** of both sets on Jev, once TypeSafe has credits, with
   `compare.py` against rounds 4 and 5.

## Open questions

| # | Question | Options | Recommendation |
|---|---|---|---|
| 1 | Is `answered` removed or kept beside the guard? | remove · keep, with a fallback that asks `next_step` again without `reply` | **Remove (the owner, 2026-11-28).** The guard checks that a reply is grounded; whether the agent read *enough* is left to the evals, with no runtime check. In round 5 its overrules picked tools Jev scored 0.03 to 0.18, and the extra reads did not change the replies |
| 2 | How strict is R2? | where the target came from (decision 3) · also that the person named or picked it | **Where it came from.** Naming is meaning, which code matches badly both ways ("the database one" refused, "don't restart app-01" let through); the confirm card asks the person |
| 3 | Is R5, evidence, in this ADR? | now · later | **Later.** It puts a required field on the writer, and DeepSeek already fails the schema often |
| 4 | Do R3 and R4 count as guard refusals? | yes · no, they are route refusals like any 409 or 422 | **No.** They come back from core-api as refusal codes, as every refusal does |

## Owner's answers (2026-11-28)

1. **Remove `answered`.** The guard checks that a reply is grounded; whether
   enough was read is left to the evals.
2. **R2 checks where a target came from,** not whether the person meant it;
   the confirm card asks them.
3. **Evidence (R5) waits** for a later ADR.
4. **R3 and R4 are route refusals,** answered with a code like any other, and
   don't count toward `max_guard_refusals`.

## Alternatives considered

- **Keep fixing the prompts.** Five rounds show where that goes.
- **Required tools per ticket type** (the pattern in the owner's reference
  doc, "Agent Loop Design Principles"). It moves per-case rules from the
  prompt into code; R1 asks for a read of *what the person named* instead,
  which needs no ticket types.
- **Force a final answer at the cap, marked partial** (the same doc's
  principle 8). Hard rule 3 sends a turn the guard couldn't satisfy to a
  person instead.
