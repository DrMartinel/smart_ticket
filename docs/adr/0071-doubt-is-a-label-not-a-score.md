# ADR-0071: A doubt is a label, not a score

**Status:** Proposed (2026-12-05)
**Date:** 2026-12-05
**Supersedes:** ADR-0003's trust score (its ban on the LLM's self-confidence stays); the `t_route` label in ADR-0066
**Builds on:** ADR-0060 (triage routes, the agent answers), ADR-0066 (route straight to the AI's category)
**Retires:** the trust-score calibration (`fit_trust_score.py`, `choose_thresholds.py`, `trust_model_*.json`)

## Context

ADR-0003 put a trust score in core-api so the LLM could not score itself. It
was a hand-set logistic model over retrieval and category features, compared
with `t_auto` and `t_route`. Then three things changed:

- ADR-0060 removed the auto-reply branch. `t_auto` went with it.
- ADR-0066 sends every ticket to the team of the AI's category, whatever the
  confidence. A doubt only labels the decision. `t_route` no longer chose a
  branch; it only decided whether `trust_below_route_threshold` was written.
- By then the score's features were Jev's top passage, the margin and the
  passages' total. The floor (`retrieval.floor`) and the category bar
  (`classification.min_confidence`) already read those numbers directly.

So the score was one more number that changed nothing a person saw, and its
coefficients were never fitted (TODO 28 waited on ≥500 pairs that ADR-0051
mostly stops arriving). A reviewer was shown "trust 0.64" next to a reason
that a plain comparison already explained.

At the same time the proposal shape still had `route_to_team`, which proposed
the thing the router does anyway, and a `self_confidence` that nothing read.

## Decision

1. **The trust score is removed.** No `TrustScore`, no `trust_scorer.py`, no
   `ai_runs.trust_score` column, no `routing:` section in `thresholds.yaml`,
   no trust-drift alerts. `retrieval.margin` goes too: nothing read it.
2. **A doubt is the first failed plain comparison,** recorded as the decision's
   `reason_code` on `auto_route`: the retrieval floor, the category bar, a
   category that isn't routable, or the LLM's `insufficient_context`.
   Only the first is recorded.
3. **`insufficient_context` has its own `ReasonCode`.** It used to be written
   as `retrieval_below_floor`, which hid whether the model or retrieval
   doubted. `trust_below_route_threshold` stays in the enum, marked no longer
   produced, so old rows still read.
4. **The proposal kinds are `no_runbook`, `runbook` and
   `insufficient_context`** (`propose.v12`). `no_runbook` says no runbook
   fits and gives a rationale for the team. No kind carries the LLM's
   self-confidence. Few-shot examples of the old shape are not offered.
5. **ADR-0003's ban stands.** No input to the router carries the LLM's
   self-confidence; a test checks every router input type for it.
6. **Branches are unchanged:** `block`, `escalate`, `hitl` (a runbook, or an
   unknown proposal kind), `auto_route`.

## Consequences

- One fewer number to explain or calibrate. What a reviewer reads is the
  reason, which names the comparison that failed.
- `ai_runs` loses `trust_score` and `llm_self_confidence` (migration
  `tickets/0027`). Old rows' values are dropped; the signals that fed the
  score are still in `trust_signals`.
- The console's trust row and contribution list are gone. Old proposals'
  `route_to_team` still has a label.
- `evals/record_run.py` no longer records `t_auto`/`t_route`. The calibration
  scripts and scikit-learn leave the evals package.
- `propose.v12` needs an eval run before its numbers can be quoted.
- If a learned score is wanted later, it comes back as a new ADR with fitted
  coefficients and a decision it changes, not as a label.
