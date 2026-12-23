# ADR-0080: One question chooses the category; yes/no scores only add tags

**Status:** Accepted (2026-12-23), by the owner
**Date:** 2026-12-23
**Keeps:** ADR-0017 (Jev chooses the category), ADR-0066 (a doubt never changes the team), ADR-0049
**Changes:** the router's "security tag first" rule, which came with the tags (b4949790) and had no ADR; ADR-0066 decision 2, for a
non-routable category, which now waits for a person instead of going to the fallback team

## Context

Since the multi-tag change (b4949790, 2026-12-07) triage asked Jev one yes/no question per category
and took the highest score at or above 0.65 as the ticket's category. The full run of 2026-12-23
failed the category gate (platform F1 0.02, other 0.00). The same 523 tickets, asked both ways:

| Question | Right | No category |
|---|---|---|
| One yes/no per category, >= 0.65 | 0.551 | 125 |
| The same scores, highest wins | 0.707 | 0 |
| One choice question, `category.v3` | **0.904** | 0 |

Asked alone, a category says yes to its neighbour's tickets. Only a question that shows all of them
makes Jev compare.

The router also put a security tag first. On those tickets security had the highest yes/no score 94
times; in 19 the choice question said another category, and the label agreed with the choice all 19
times. With the rule kept, those 19 would still go to security's team.

## Decision

1. The category is Jev's answer to the choice question (`category.v*`), whatever the yes/no scores.
2. A second request scores each category yes/no (`category_tag.v*`). Another category scored at least
   `classification.min_tag_score` is an extra tag, `classification.max_tags` tags in all. core-api
   sends both numbers with the request, as it does the retrieval floor.
3. `ClassificationSignals.tags` is the choice, then the extra tags. The router keeps that order: an
   extra tag, security's included, never becomes the category.
4. An unsure choice still goes to its category's team, with `tag_low_confidence` as the reason, as
   ADR-0066 says. The tags change had sent it to the fallback team.
5. A tag that is not routable sends the ticket to a person, an extra tag included, whatever other
   doubt came first; that doubt stays the reason. Before, an earlier doubt routed it to the
   held-back category's team.
6. The description tuner predicts with both questions, as triage does.

## Consequences

- One more Jev request per ticket. If either fails the run fails, and the ticket goes to the fallback
  team as `ai_engine_unavailable`: a run without its tags would hide a private one (ADR-0068).
- **A guardrail is relaxed:** a ticket with security as an extra tag goes to its category's team, not
  security's. The tag stays on the ticket. The hard gates (injection, critical PII, a failed mask) are
  unchanged.
- `min_tag_score` is not calibrated: no golden ticket is labelled with more than one tag.

## Rejected

- **Lowering or dropping the 0.65 cut-off.** 0.707 at best.
- **Dropping the yes/no questions.** Extra tags feed cues, private-tag visibility and the tag report.
