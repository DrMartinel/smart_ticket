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
