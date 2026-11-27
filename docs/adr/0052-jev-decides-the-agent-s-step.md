# ADR-0052: Jev decides each agent step; the chat model writes it

**Status:** Proposed (2026-11-27). Drafted after the first live run of F15's
cloud cases. The owner answered its four open questions the same day
(*Owner's answers*); the prototype is built behind `AGENT_DECIDER`, off by
default.
**Date:** 2026-11-27
**Amends:** ADR-0046 decision 9 (what the model sees) and decision 15 (where
the agent's limits live), and the `JevClient` boundary ADR-0015 set ("only
masked ticket text and KB text"). In F15: §h.6 (the graph) and FR-F15-014.
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0003 (no model
scores itself), ADR-0012 (ai-engine is the only model client), ADR-0015 and
ADR-0017 (Jev answers choice questions, code reads its probability),
ADR-0046 (the agent graph)
**Touches:** ai-engine `graph/nodes/agent/choose.py`, `core/prompts/`,
`graph/agent_state.py`, `schemas.py`; core-api `infrastructure/dtos.py`
(`AgentLimits`, `AgentTurnResponse`), `apps/agent/models.py` (`AgentTurn.decisions`),
`apps/agent/domain/vocabulary.py`, `router.py` (`ReasonCode`),
`thresholds.yaml` `agent:`

## Context

Each agent step is one call to the chat model (DeepSeek since 2026-11-26).
The call carries the whole tool list and returns one action: a tool call
with its arguments, a reply, or, on the chat, a hand-off.

On 2026-11-27, F15's nine cloud cases (`evals/golden/agent_cases.jsonl`)
ran live against the local stack on `agent.v4`:

- With 8 calls and 48,000 tokens a turn, 4 of 9 passed. Three turns ran out
  of steps or tokens after five to seven reads. With 16 calls and 160,000
  tokens (CR-2026-019), 8 of 9 passed.
- Every call resent 6,500 to 8,000 tokens, growing with the results. About
  5,200 of them are the chat's tool list. The longest passing turn used
  149,700 tokens over 14 calls.
- Two refused metric queries in the re-run were the model's own mistakes:
  it filtered a volume metric by `server_id`.
- Nothing measures how sure the model is of a step. ADR-0003 keeps a model's
  word about itself out of every decision, so there is nothing code could
  check before a step runs.

Jev (TypeSafe's System One, ADR-0015) answers a choice question about a
JSON state with a probability for each option. It already chooses the
reranked page (ADR-0026) and the category (ADR-0017), and code compares its
probability with a floor. It writes no text and no arguments.

## Decision

1. **Jev chooses each step's action.** A step first asks Jev one choice
   question (`core/prompts/agent_decide.v*.json`). Its options are the tools
   the step may use (no write tool after a flagged result, as now), `reply`,
   and, on the chat, `hand_off`. Each option's description is the tool's own
   `description`. The state is what the chat model sees now: the time, the
   person's language, the surface, the earlier turns, the masked message,
   this turn's results so far and the steps left.
2. **The chat model writes the chosen action only.** The chat model is then
   asked for that action alone: the arguments for the chosen tool (shown
   only that tool's schema), the reply text and its choices, or the
   hand-off's text and summary. Its answer is validated as now, the tool
   name fixed to Jev's choice, and an invalid answer is asked again once
   (ADR-0046 decision 12, amended).
3. **Code checks Jev's probability.** `thresholds.yaml`
   `agent.min_decision_confidence` is sent in `AgentLimits`. A step whose
   chosen option is below it stops the turn as
   `AgentStopReason.DECISION_LOW_CONFIDENCE`, which core-api records as
   `ReasonCode.AGENT_DECISION_LOW_CONFIDENCE`, and the turn hands off like
   any other stop. The probability is Jev's, not the chat model's, so
   ADR-0003 holds.
4. **A Jev failure hands off, never falls back.** An error or an unusable
   answer from Jev stops the turn as `model_unavailable`, as a chat-model
   failure does now. The chat model never decides in Jev's place.
5. **It is a setting, off by default.** `AGENT_DECIDER` in `.env.example`
   chooses `model` (today's single call) or `jev`. The template ships
   `model` until the live cases pass on `jev`.
6. **Each turn stores Jev's choice of every step.** `agent_turns.decisions`
   holds one entry per step Jev chose (the step, the option and its
   probability), the reply, the hand-off and a choice below the floor
   included, so the floor can be set from data. ai-engine sends them as
   `AgentTurnResponse.decisions`, defaulted to none, and logs each one.

7. **Jev chooses the card; code builds it.** When Jev chooses `reply` and
   the turn's results issued refs, Jev answers one yes/no question per ref
   (`agent_decide.v*.json` `offer`): should the reply offer this item as a
   button? Code offers the refs at or above `thresholds.yaml`
   `agent.min_choice_confidence` (0.4 🔧), highest first, up to
   `max_choices`, and tells the writer which buttons the card shows; the
   writer's own `proposed_choices` is dropped. A Jev failure here hands off as
   `model_unavailable`. The probabilities are stored with the step's decision
   (`offers`). With the floor `null`, the writer proposes the card as before.
   Added after the 2026-11-27 runs, where the writer named the candidates in
   its text but sent no buttons.
8. **An earlier turn carries its card.** `AgentEarlierTurn.choices` (kind, id,
   label) goes with each earlier turn, in both services, and the prompt and
   Jev's state show them with their full ids, so a later "both" or a pressed
   label names the items without listing them again. Refs and new buttons
   still come only from the turn's own results (ADR-0046 decision 17).

9. **A reply Jev chose stands only if the results answer.** *Removed by
   ADR-0054 (the owner, 2026-11-28): the guard checks that a reply is grounded,
   and whether enough was read is left to the evals.* When Jev chooses
   `reply` with more than one step left, Jev also answers one yes/no question
   (`agent_decide.v*.json` `answered`): do the results so far answer the
   person, or is what is still open something only they can say? Below
   `thresholds.yaml` `agent.min_answered_confidence` (0.5 🔧), the step takes
   Jev's likeliest read-only tool not yet called this turn, and the decision
   records `instead_of: reply` and the probability. A reply right after one
   it overruled stands, so it never takes over twice in a row; with every
   read tool called, the reply stands too. A Jev failure here hands off as
   `model_unavailable`. Added after the 2026-11-27 held-out run, where Jev on
   `agent_decide.v7` replied after reading only the alerts in five of
   eighteen cases.

10. **The turn carries its surface's query catalog.** core-api sends
    `AgentTurnRequest.catalog` (in both services, defaulted to none): the
    metrics with what each shows and their labels, the log datasets and
    fields, the trace fields and the caps, as the surface's catalog route
    answers them, and only for a person who holds that route's permission
    (`Permission.INFRA_READ_OWN` on the chat, `INFRA_READ` on the console).
    Jev's state shows it as `can_query`, and the writer's prompt (and the
    model decider's) under "What a query may name". The catalog tool is not
    offered on such a turn. The catalog holds no one's data; the person's
    own resources are still read only when a step chooses to (the owner's
    answer 5). It is not a step and counts against no cap. Added after the
    2026-11-27 round 3 run, where Jev replied from an alert in HO-F15-01
    without reading app-01's disk: it had not called the catalog tool, so it
    could not know a root-disk metric existed. Prompts `agent_decide.v9`,
    `agent_write.v6` and `agent.v7`.

11. **A change acts on one item a call, and its card gets a closing note.**
    A change tool is chosen for an item the person named or chose, never one
    assumed. When they named or chose several, the step prepares one of
    them, and the rest come in later turns. A confirm route's 202 still ends
    the turn, but first the writer (`agent_write.v*`, under either decider,
    with no Jev call) writes one note for the card: what is ready to
    confirm, and which of the asked-for changes are still to come. The note
    offers no buttons. With no step or token left, or a failed or invalid
    note, the turn ends at its card with no note, never a hand-off, since a
    hand-off would drop the pending change. Several changes on one card are
    ADR-0047 decision 5 (F16), not this. Added after the 2026-11-27 round 4
    run, where Jev handed off "Both" in EC-F15-05 in every run, following
    the rule that a change needs "exactly one" item. Prompts
    `agent_decide.v10`, `agent_write.v7` and `agent.v8`; the owner's answer 6.
    *Tightened after round 5:* on `v10`, Jev read "the production app
    server", which fits two servers, as naming both, and prepared app-01's
    reboot without asking; on "Both" it then prepared app-01 again. A
    description that fits several items now names none of them, and the
    agent asks. Several are chosen only by naming each or by "both" or "all
    of them" in answer to such a question. A change an earlier reply says is
    waiting for confirmation is not prepared again (`agent_decide.v11`,
    `agent_write.v8`, `agent.v9`; no live run yet: TypeSafe's credits ran
    out during round 5).

## How the earlier decisions still hold

- **The LLM proposes, code decides.** Jev's choice and the chat model's
  arguments are both proposals. core-api still decides every tier, refusal
  and write, and the graph's caps still stop the loop.
- **Masked text only.** Jev sees what the chat model sees now, which is
  masked (ADR-0046 decision 9). Text other people wrote stays wrapped as
  untrusted.
- **Injection.** Untrusted text now reaches a second model. Jev can only
  pick one of the options it is given, and after a flagged result those are
  read tools, `reply` and `hand_off`.

## Consequences

- Tool results leave the deployment to TypeSafe as well as DeepSeek: masked
  cloud names, metric values and masked log lines (the owner's answer 1).
- A step makes two model calls instead of one. The chat model's prompt
  loses the tool list, about 5,200 tokens of each call, and gains one
  tool's schema. A step's Jev call and its writer call count as one of
  `max_steps`, and only the writer's tokens count against
  `max_model_tokens_per_turn` (the owner's answer 4).
- A low-confidence step hands off where today the model would act. Until
  the floor is set from recorded probabilities, it ships `null` (off).
- A new prompt file and a new question file, each versioned and eval-gated:
  the writer's system prompt (`agent_write.v1.md`, told the action is
  chosen) and `agent_decide.v1.json`.

## Alternatives considered

- **Jev for narrow choices only** (which listed resource, whether to hand
  off). Smaller and easier to measure, but per-case logic, which the owner
  prefers edge cases not to become.
- **Keep one call and cut the tool list by surface or by step.** Cheaper,
  but leaves no probability code can check.
- **Let the chat model decide when Jev is unsure.** Treats low confidence as
  a reason to trust the model that ADR-0003 keeps out of decisions.

## Owner's answers (2026-11-27)

1. **Tool results may go to TypeSafe.** Jev sees the same masked state as
   the chat model.
2. **Below the floor, the turn hands off.** No choice card in its place.
3. **Jev's choice and probability are stored in the database.** On the
   turn rather than on `agent_steps`: a step row exists only for a tool call,
   and the reply, the hand-off and a choice below the floor are decisions
   too.
4. **A step's Jev call and its writer call count as one step**, and only the
   writer's tokens count against the token budget.
5. **The query catalog comes with every turn; the person's resources do
   not.** The catalog is the system's, the same for everyone on a surface.
   The person's servers, volumes and networks are their data, read only
   when a step chooses a listing tool (decision 10).
6. **Several changes go one at a time.** "Both" prepares one change now and
   says which come next, until F16's grouped actions exist (decision 11).
