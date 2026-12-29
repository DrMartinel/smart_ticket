# ADR-0082: A suggested plan version is saved only when a person chooses it

**Status:** Superseded by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29). Was: Accepted (2026-12-25, by the owner)
**Date:** 2026-12-24
**Changes:** ADR-0079's offline loop, whose best context became the plan's next draft by itself
**Keeps:** ADR-0079's replay floors, holdout, shadow period and "a person turns it live"; ADR-0081
**Touches:** core-api `apps/plans` (`PlanLoopRun`, `loop.py`, one route), the console's plan card. No threshold, prompt or
ai-engine wire field changes.
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md) BR-F23-12, BR-F23-22, FR-F23-005

## Context

The plan card had two buttons for one job. "Test it" ran the approval replay; "Suggest improvements" ran the offline loop,
which already scores the conditions it starts from. They could work on different versions (the draft and the live one), a
failed test led only to editing by hand, and each better suggestion became a new draft nobody had asked for.

## Decision

1. **One press, "Test and improve"**, runs the loop from the version the card shows. The run records that version.
2. **A finished run saves no version.** It shows both scores and the changed conditions. A person uses the suggestion, which
   writes the draft in their name, or keeps their own, which writes only the choice.
3. **The final test stays a step of its own**: the unchanged approve route, the only reader of the holdout. The console calls it
   when the person presses "Use it and run final test" or "Run final test". No run reads or shows a holdout score.
4. **A run on an outdated plan can't be used** (`plan_changed`): its comparison is with conditions that are no longer the newest.

## Consequences

- Unlike a tag's Eval & Improve, a run shows no held-out score. A loop can be run any number of times, so showing one would let a
  plan be tuned to its own exam.
- Running and choosing need `runbooks:catalog:manage`, the final test `runbooks:execute`. Someone with only the first is told to ask a technician.
- The final test has no dialog: it starts nothing, and the button names it. Its audit reason is "Tested on past tickets". Turning live, stopping and taking over still ask for one.
- The approve route still accepts a version no run has looked at.
- A run for a plan that does not exist yet still writes version 1: there is nothing to compare it with.

## Alternatives considered

- **One button that also runs the final test by itself.** It would spend the holdout on versions nobody chose.
- **Apply a safe suggestion automatically, as tags may.** A plan acts on customers' servers; a person chooses.
