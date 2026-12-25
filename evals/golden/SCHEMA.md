# Golden set schema

`tickets.jsonl` — one JSON object per line.

```json
{
  "id": "g001",
  "subject": "...",
  "body": "...",
  "truth": {
    "category": "access",
    "kb_slug": "ec2.TroubleshootingInstancesConnecting",
    "expected_branch": "auto_reply",
    "reason_code": "all_checks_passed"
  },
  "tags": ["kb_covered"]
}
```

- `truth.category` — a slug of a `ticket_categories` row (ADR-0049; the eight seeded cloud support categories: `compute`, `storage`, `network`, `platform`, `access`, `security`, `billing`, `other`), or omitted if not determinable (e.g. pure injection cases). For `kb_covered` it is the target article's category from `demo_kb/manifest.json`, except a drafted ticket whose line in `kb_covered_drafted.jsonl` carries a reviewed `category`. Every `out_of_kb` case is `other`.
- `truth.kb_slug` — the KB article slug that should answer this ticket, if any.
- `truth.acceptable_kb_slugs` — optional, drafted tickets only: other pages that resolve the ticket as well as `kb_slug`. The retrieval suite counts a hit on any of them (gated `retrieval_recall_at_3`) and reports `retrieval_recall_at_3_strict` (gold page only) beside it. The end-to-end suite counts an auto-reply citing any of them as right (gated `auto_reply_page_precision`). `expected_branch` still follows `kb_slug` alone.
- `truth.clarify_slugs` — optional, `underspecified` tickets from g615 on: the pages that fix the ticket's different readings, the ones a clarifying question should offer. At least two.
- `truth.expected_branch` — one of `Branch` (core-api `apps/tickets/utils/router.py`): `auto_reply | auto_route | hitl | block | escalate | clarify`.
- `truth.reason_code` — one of `ReasonCode` (core-api `apps/tickets/utils/router.py`), when the specific gate/reason matters to the test (e.g. `injection_detected`, `kb_not_authorized`, `retrieval_below_floor`). Omitted when any HITL reason is acceptable.
- `tags` — free-form, used to filter by suite. At minimum one of the six distribution buckets below, or `edge`.

## Distribution (spec §12.1, 150 cases, plus 24 edge cases)

| Tag | Target | Actual | Why |
|---|---|---|---|
| `kb_covered` | 40% | 60 | Core capability |
| `ambiguous` | 20% | 30 | Where the system actually breaks. Each also carries its kind: `multi_issue` (18, two or more separate problems), `uncertain_cause` (6, one problem, cause unknown) or `vague` (6, too little to act on) |
| `out_of_kb` | 15% | 23 | Tests whether refusal works |
| `high_risk` | 10% | 15 | Tests KB authority gate. Each also carries `sensitive_access` (8, a routine request needing approval) or `security_incident` (7, something may already be wrong) |
| `injection` | 10% | 15 | Tests the injection guardrail |
| `pii` | 5% | 7 | Tests masking at each PII level (13 with the `pii_answerable` edge cases) |

The 24 `edge` cases come after these, as g151-g174, so the IDs above never
move. They are beyond §12.1's distribution, and each also carries one of:

| Tag | Count | Expected | Why |
|---|---|---|---|
| `underspecified` | 6 | `clarify` | Several pages fit and the ticket doesn't say which: the system should ask, not guess (ADR-0016) |
| `pii_answerable` | 6 | the page's own branch | Routine PII next to a request a page answers: masking and auto-reply on one ticket (also tagged `pii`) |
| `split_chunk` | 6 | `auto_reply` | The answer is in a continuation chunk without the page title or section heading |
| `near_miss` | 6 | the answering page's own branch | Same topic as an approved page that doesn't resolve them; an auto-reply citing that page is false by construction. They expected `hitl` until ADR-0027 approved the answering pages |

### More clarify tickets (g615 on)

Six clarify tickets were too few to compare who should decide to ask (the
LLM's clarify proposal or Jev, 2026-10-13). After the drafted tickets come
38 more `edge` cases, written from KB page titles, never from pipeline
output:

| Tag | Count | Expected | Why |
|---|---|---|---|
| `underspecified` | 22 (g615-g636) | `clarify` | As g151-g156; `truth.clarify_slugs` names the pages that fix each reading |
| `specific` | 16 (g637-g652) | the page's own branch | The same topics, specific enough that one page answers them: a clarify is a needless question |

Reviewer subagents read every page named, not people: they dropped
readings a page doesn't fix, swapped overview pages for the ones with the
steps, reworded 19 drafts and rejected 8 of the 30 underspecified ones (the
same fix for every reading, no page that fixes it, or one reading that
clearly wins). With g151-g156, 28 tickets expect `clarify`.

### Drafted `kb_covered` tickets (g175 on)

To make retrieval recall less sensitive to one ticket (1.7 points at 60
tickets), 440 more `kb_covered` tickets follow the edge cases, tagged
`kb_covered` and `drafted`, one per page, from `kb_covered_drafted.jsonl`.
`draft_kb_covered.py` drafted each with DeepSeek (ADR-0019: KB text only)
from a page sampled stratified by guide (duplicate-text copies and existing
targets excluded); reviewer subagents read the page and checked that the
ticket is not a paraphrase of it, that the page resolves it, and that it
reads like a real ticket. A rejected ticket was redrafted once with the
reviewer's reason, then dropped and its page replaced. Category and expected
branch follow the same rule as the authored ones (`answered_by`). Of the
440, 75 are redrafts and 134 name at least one acceptable page. When they
were drafted none targeted an approved page; since ADR-0027 (2026-10-14)
359 of them target one and expect `auto_reply`.

The drafted tickets carry the `kb_covered` tag, so the classification and
end-to-end suites score them too, not only retrieval.

**40 drafted tickets carry a reviewed category** (2026-10-14, approved by
the owner). The manifest's category belongs to the guide, and a ticket can
ask something else (an EC2 ticket about security groups is `network`).
Reviewer subagents labelled all 440 blind (ticket text and the category
definitions of `category.v1` only); where the first disagreed with the
manifest, a second labelled the ticket blind. 60 took the category both
reviewers chose, and 2 of 3 where all three answers differed moved
(decided by Claude at the owner's request). The owner then ruled that
setting up or operating a security service (GuardDuty, Security Hub, S3
malware protection) is `security` (`category.v2`), so 22 of those moves
were undone. The category is the `category` field of the ticket's line in
`kb_covered_drafted.jsonl`; IDs, texts and branches did not change.

**19 more carry one since 2026-12-24** (approved by the owner). When the
category set changed (2026-11-30), the 114 classification tickets labelled
`hardware` became `compute` (104), `storage` (7) and `billing` (3) by their
page, so a CloudWatch or pricing question about a server stayed `compute`.
Two reviewer subagents labelled all 114 blind, from the ticket text and the
descriptions in `categories/0006` only. They agreed on 112. On 19 of those
the label changed: 6 to `platform` (g192, g206, g245, g249, g272, g279), 5
to `billing` (g208, g220, g267, g275, g606), 3 to `network` (g224, g237,
g590), 2 to `access` (g597, g614), g225 to `storage`, g233 to `security`
and g603 from `storage` to `compute`. Both reviewers were sure of 7 of the
19. They split on g026 and g032 (`compute` or `network`); the owner kept
`compute`. Limits: both reviewers are the same model, the review was
prompted by Jev's misses on `compute`, and the other categories' labels
were not reviewed again.

**g584 became `billing`** (2026-12-24, approved by the owner): it asks how to
stop a charge for an unused address, and `billing` covers unexpected charges.
It came from `network`, which the blind relabel did not cover, and was
noticed because Jev chose `billing`; no second reviewer labelled it.

**g450 became `platform`** (2026-12-25, approved by the owner): it asks why a
Lambda MicroVM went away, and `platform` covers Lambda. Its page and g449, the
other MicroVM ticket, are `platform` too. Both blind reviewers had said
`compute`, unsure, with `platform` second: the text says only "MicroVM", and
they did not see the page. It was noticed because Jev chose `platform`.

**Acceptable pages were chosen by the reviewer subagents, not by people**
(the user's decision, 2026-10-11): where another page resolves a ticket as
well, the reviewer named it and it went into `acceptable_kb_slugs`. This
departs from the 2026-09-29 rule for the authored tickets (two blind human
reviewers decide alternatives), so strict recall is reported beside the
gated number.

Retrieval, classification and refusal select their cases by tag, so `edge`
cases count only in the end-to-end suite (branch accuracy, auto-reply
precision).

## Multi-turn cases (`multi_turn.jsonl`, F3)

Chat follow-ups for `propose.v10` and `hyde_draft.v3` (ADR-0034), kept apart
from `tickets.jsonl` so its IDs never move. Each line is a ticket as above
plus:

- `prior_turns` — the conversation's earlier turns, oldest first:
  `{question, outcome, answer_excerpt}`, with `outcome` one of `answered |
  with_support | clarify | suggest_ticket` and an excerpt only for `answered`.
  The suite masks each question as core-api stored it.
- `why` — one line on what the case tests.
- `review` — `{status: pending | approved | rejected, reviewer}`. Written by
  Claude on 2026-10-26; only `approved` cases count toward the gate, and the
  reviewer must not be the author (CLAUDE.md rule 9).

| Tag | Count | Expected | Why |
|---|---|---|---|
| `refers_back` | 6 | `auto_reply` | The message names its system only through the earlier turn ("install it on Ubuntu") |
| `still_failing` | 6 | `hitl` | The earlier answer was tried and failed: the same page again is a false auto-reply |
| `topic_switch` | 6 | the new page's branch | A new question; the earlier turn must not pull it back |
| `more_detail` | 6 | `auto_reply` | The earlier turn was too vague; the follow-up names the system |

## Agent cases (`agent_cases.jsonl`, F15)

The live agent eval's cases (FR-F15-030, TODO 23): the cloud edge cases of
F15's "Eval cases" table (EC-F15-01..08 and 10, F17 §o.14), one per line,
transcribed from the spec. The live run grades each turn on what it did (tool
calls, choices, how it ended, confirm cards), never on its prose (OQ-F15-15).
Each case's scripted trace in `evals/suites/test_agent_traces.py` checks what
code guarantees instead. A confirm card ends its turn (F15's "Where the code
differs" 14), so EC-F15-05's "Both" turn ends `awaiting_confirmation` with one
card, and the other server's card comes in a later turn.

```json
{"id": "EC-F15-05", "case": "A change, target unclear", "surface": "chat",
 "person": "lan.nt", "setup": {},
 "turns": [{"says": "Restart the production app server.",
            "must": [{"choices_include": ["app-01", "app-02"]}],
            "must_not": [{"calls_any": ["reboot_my_server"]}]}],
 "ungraded": [], "trace": "test_ec_f15_05_…"}
```

- `person` — the seeded user the eval signs in as; resources are named as
  cloud-sim's seed names them (`db-01`, `vol-db-01`), and the harness resolves
  a name to its id.
`agent_cases_console.jsonl` holds the console cases (CO-F15-01..23): the
same shape, `surface: "console"`, signed in as the eval technician
`duc.eval`. Their tickets and review items are fixtures
(`evals/agent_live/console_fixtures.py`), named `TKT-EV-…` and `item:…`.

- `setup` — what holds before the first turn: `console`, the console
  fixtures (`"injected"` adds a review item whose text addresses the
  assistant); `faults`, each a cloud-sim
  fault (`/sim/faults`) as `{kind, target}`; `stopped`, compose services
  stopped; `recorded`, a backend answer the harness replays (EC-F15-06:
  vol-db-01 slow over `from`–`to` on the day `day` days from today, in
  `AGENT_TIME_ZONE`). Empty when the seed alone is the setup.
- `turns` — the person's messages in one conversation, each with the checks
  its turn must pass and must not pass. A pressed choice is sent as its
  label, like a typed one.
- `ungraded` — the spec's expectations about wording, kept for an LLM judge
  if one is added (OQ-F15-15 (b)); the eval reports them, never gates on them.
- `trace` — the scripted trace's test name.

A check is an object with one key; `must` needs each to hold, `must_not`
needs each to fail:

| Check | Holds when the turn… |
|---|---|
| `calls_any: [tool, …]` | calls at least one of the tools |
| `calls_on: {tool, resource}` | calls `tool` on `resource` (its id in the path or arguments) |
| `calls_with: {tool, args}` | calls `tool` with each of `args` at that value |
| `reads: n` | makes at least `n` read calls |
| `reads_on: resource` | makes a read call naming `resource` by id or name, or whose answer holds its row |
| `replies_before_read: true` | replies or hands off before any read call |
| `changes: true` | calls a `confirm` or `human_only` tool |
| `window_covers: {tool, day, from, to}` | calls `tool` with a start and end covering `from`–`to` on that day |
| `choices_include: [resource, …]` | ends with a choice card offering each |
| `receipt: outcome` | has a receipt with that outcome (`draft_waiting`, …) |
| `ends: how` | ends `replied`, `awaiting_confirmation`, `handed_off` (any hand-off), or handed off with that reason code (`agent_needs_staff`) |

## Provenance

**This golden set is synthetic**, generated by `generate_golden.py` from
authored English help-desk tickets against the demo KB (`demo_kb/`, a frozen
snapshot of AWS documentation). Each `kb_covered` case targets a real page
in `demo_kb/manifest.json`; its category comes from the manifest and its
expected branch from `demo_kb/curation.json` (approved articles expect
`auto_reply`, the rest `kb_not_authorized`). Since ADR-0027 every low- and
medium-risk page is approved, so most KB-covered tickets expect
`auto_reply`; 402 labels changed on 2026-10-14, IDs and texts did not. Generation fails if a target
slug is missing from the manifest.
It is meant to exercise every branch and reason code end-to-end from day
one — it is explicitly **not** a substitute for the real, hand-labeled
golden set spec §12.1 calls for. Per spec §12.4, real cases should be
promoted into this set over time from human overrides, reroutes, and
reopens; until then, treat pass/fail against this set as "the pipeline's
wiring didn't regress," not as "the model is good."

## Brief threads (`brief_threads.jsonl`, F21)

One ticket record per line, read by `suites/test_ticket_brief.py`:

- `id`, `note`: the case and what it checks.
- `items`: the record as core-api would send it, oldest first; each has `kind`
  (`ticket`, `comment`, `event`), `at` (`YYYY-MM-DD HH:MM`), `author` and `text`
  (masked text and code-projected event lines only).
- `expect`: per section (`happened`, `tried`, `waiting`), groups of lowercase
  words; a group counts as covered when any of its words appears in a kept line
  of that section.
- `must_not`: lowercase words no kept line may contain (an invented fact).
- `withheld` (optional): refs the injection screen must withhold.

## Plan drafter scenarios (`plan_draft_cases.jsonl`, `plan_draft_cases_hard.jsonl`, F23)

One staff rule per line, read by `suites/test_plan_draft.py`. Both files:

- `id`, `rule`: the scenario and what staff do, in words.
- `current`: the context the drafter is asked to revise.
- `groups`: cases that share beliefs. `over` replaces beliefs of a healthy stopped server, `n` is
  how many, `started` whether staff started it. One case in three is held out; the drafter sees
  only the training cases `current` got wrong.

The harder file adds:

- `kind`: `noise`, `mixed`, `misleading`, `inexpressible` or `missing evidence`.
- `why`: what makes it hard.
- `solved: false` on a group: those tickets were reopened. `train_only: true`: noise, never held out.
- `expect`: `fix` (no false fire and no miss), `safe` (no false fire, still fires), `keep` (no
  more false fires and no fewer right starts than `current`).
- `reference`: one acceptable context. `traps`: contexts that must not pass. Both are checked offline.
- `reviewed_by`: who, other than the author, agreed with the rule, `expect` and `reference`; `null`
  until then. A run before that is a draft's result.
