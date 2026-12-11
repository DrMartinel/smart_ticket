# 6. F22 Reply drafting: a draft reply to the requester, on request — NEW

Should · Wave 10 · implements
[ADR-0078](../../adr/0078-a-reply-draft-is-written-on-request-and-a-person-sends-it.md) (Accepted) · builds on
[F21](06-F21-catch-up-brief.md) / ADR-0077 (written on request, cite or drop), [F20](06-F20-solved-before.md) /
ADR-0076 (similar solved tickets; amended here), [F17](06-F17-infra.md) / ADR-0074 (cues),
ADR-0053 (authorized KB pages above Jev's bar), [F3](06-F3-requester-chat.md) (public replies, reopens, ratings),
[F9](06-F9-rollout-control.md) / ADR-0051 (flags), ADR-0012 (ai-engine is the only model client),
ADR-0060 (triage never answers a ticket).

**Status:** Accepted, 2026-12-11. The owner decided §k the same day: the resolver ticks the sources, the draft always
has an answer part and a questions part, statements cite or are dropped, the sent reply is compared with its draft,
the button is on the public reply box and the resolve message, flag on by default. Built 2026-12-11 on `main`: the
unit tests pass; the eval suite and a browser check have not run (TODO 47).

## a. Problem & goal

A resolver who has understood a ticket still has to write to the requester: say what is known, what to do next,
and ask for what is missing (a resource name, an error text, a time, a screenshot). The material is on the page
(the thread, the cues, authorized KB pages, F20's similar tickets), but the reply is typed from scratch, and the
questions that would unblock the ticket are often forgotten until the next round trip.

**Goal:**

1. **A Draft button** on the public "Reply to the requester" box and on the ResolvePanel message. Before pressing
   it the resolver ticks which sources the draft may read: **KB**, **Cues**, **Similar tickets**. The ticket's own
   masked thread is always read.
2. **The draft has two parts:** *statements* (what is known, what to try, what was done), each citing the input it
   rests on, and *questions* to the requester for the context the ticket is missing (0 to `max_questions`).
3. **Code keeps only what is grounded.** A statement whose refs were not all sent, or were withheld, is dropped;
   every kept line passes the regex tier of masking and the length caps. A draft with nothing left is a failure.
4. **A person sends it.** The draft fills the text box; the resolver edits and presses Send as today. Nothing is
   ever sent by the model, a task or an event.
5. **Measured from what was sent.** The sent comment links back to its draft; code stores the edit distance between
   the offered text and the sent text. Reopens and ratings of the resolution that followed are read through that link.

**Non-goals:** a draft for an internal note; a draft written without a press; the requester seeing that a draft was
used; any change to triage, routing, the agent or the chat.

## b. Process flow

```mermaid
flowchart LR
  P[Resolver ticks<br/>sources, Draft] --> F{Flag on?}
  F -- no --> O[Box: off]
  F -- yes --> B[Build input:<br/>thread + ticked]
  B --> A[ai-engine<br/>reply-draft]
  A -- fail --> X[Box: failed<br/>with code]
  A -- ok --> K[Keep cited<br/>statements]
  K --> W[(ticket_reply_drafts)]
  W --> T[Text fills<br/>the box]
```

```mermaid
flowchart LR
  T[Box text] --> E[Resolver edits]
  E --> S[Send]
  S --> C[comments.by_staff<br/>with draft id]
  C --> D[Draft row:<br/>sent comment,<br/>edit distance]
```

Nothing in the pipeline, the router, the lifecycle engine or the agent changes.

## c. State changes

None to tickets. A `ticket_reply_drafts` row goes `ready` or `failed` when written, and gains `sent_comment` once,
when a comment is sent with its id.

## d. Use cases

- **UC-F22-01 Draft a reply.** A resolver on a ticket in the work or resolve stage ticks sources and presses Draft
  in the public reply box. The box fills with the kept statements, a blank line, then the questions. Sources that
  could not be read are named under the box ("KB not read: search unavailable").
- **UC-F22-02 Draft the resolve message.** Same, from the ResolvePanel message; the prompt is told it is the
  message that goes with resolving, so the questions are what the requester should confirm.
- **UC-F22-03 Draft again.** Pressing Draft again (other sources, or after new activity) writes a new draft and
  asks before replacing text the resolver has typed or edited.
- **UC-F22-04 Send.** The resolver edits and sends. The comment is stored as today (masked inline, held if mask
  failed) and the draft row records it and the edit distance. A held comment links to no draft (TODO 47).
- **UC-F22-05 Failure.** ai-engine unreachable, the model fails, or nothing is grounded: the box shows the code;
  the resolver writes the reply by hand. The page and the ticket are unchanged.

## e. Business rules

- **BR-F22-01** A draft is written only when a person presses Draft. No task, subscriber, notice, workflow action or
  agent tool writes one.
- **BR-F22-02** The input is: the ticket's masked subject, body and visible comments (never hidden, discarded or
  mask-failed, never revealed PII), always; and, only when ticked, (a) KB passages from authorized pages that Jev
  chose at or above `retrieval.min_rerank_confidence` for the ticket's masked text (ADR-0053), (b) the ticket's
  latest cues as code wrote them (template, status, summary), (c) F20's similar tickets the resolver may read
  (`Access.ticket_filter`), each as its masked last public reply and internal note before resolution and its
  outcome (reopened, rating), never its requester or subject.
- **BR-F22-03** Each input item carries a ref (`T0` ticket, `C<n>` comment, `K<n>` KB passage, `Q<n>` cue, `S<n>`
  similar ticket). A statement must cite at least one ref, every cited ref must have been sent and not withheld,
  else the statement is dropped. Questions may cite refs and need not.
- **BR-F22-04** Every kept line fits `max_line_chars`, at most `max_statements` statements and `max_questions`
  questions, and the regex tier of masking finds nothing new in it. Placeholders from the thread stay as
  placeholders; the console shows them as the reply box does today.
- **BR-F22-05** ai-engine runs each item through the agent's injection screen; a flagged item is withheld and
  counted.
- **BR-F22-06** A draft with no statement and no question left is `failed` with `reply_draft_unsupported`.
- **BR-F22-07** A source that fails (KB search unavailable, no cues, no embedding for F20) is left out and named in
  the draft's `sources` with its code; the draft is still written from the rest.
- **BR-F22-08** No router input, signal, review decision, triage prompt, workflow or event rule, SLA clock or
  report other than F22's own reads a draft. LLM-written fields are `proposed_statements` and `proposed_questions`.
- **BR-F22-09** A comment links to a draft only if the draft is on the same ticket, was requested by the sender,
  is `ready`, has no sent comment yet and is younger than `link_window_minutes`. Otherwise the comment is stored
  unlinked; sending never fails because of the link.
- **BR-F22-10** The edit distance is the character Levenshtein distance between the offered text and the sent
  comment's `body_masked`, divided by the longer length (0 = sent as offered, 1 = nothing kept).
- **BR-F22-11** A person may write at most `max_per_person_per_hour` drafts on one ticket.
- **BR-F22-12** Behind the flag `reply_drafting`, on by default (ADR-0051), checked on every press.

## f. Functional requirements

- **FR-F22-01** `POST /api/tickets/{public_id}/reply-drafts` with `target` (`reply` | `resolve`) and `sources`
  (subset of `kb`, `cues`, `similar`) writes and returns a draft, or a refusal.
- **FR-F22-02** `comments.by_staff` and the resolve move accept an optional `reply_draft_id` and record the link
  under BR-F22-09 in the same transaction as the comment.
- **FR-F22-03** The reply box and ResolvePanel show the three source toggles (remembered per person for the session),
  the Draft button, the source notes and the failure code; they never send.
- **FR-F22-04** ai-engine `POST /v1/tickets/reply-draft` screens items, asks the model for statements and questions
  with refs, and returns them with the withheld refs, or a 502 when no valid answer came back.
- **FR-F22-05** An eval suite `evals/suites/test_reply_draft.py` on golden threads checks grounding and that the
  questions ask for what the thread lacks; it enters the gate after its first run.

## g. Data changes

`ticket_reply_drafts` (core-api `apps/tickets`):

| Column | Type | Note |
|---|---|---|
| `id` | uuid | `BaseModel` |
| `ticket` | FK tickets | |
| `requested_by` | FK users | |
| `target` | text | `reply` \| `resolve` |
| `sources` | jsonb | per source: ticked, read, code, refs sent |
| `state` | text | `ready` \| `failed` |
| `failure_code` | text | blank when ready |
| `proposed_statements` | jsonb | `[{text, refs}]`, kept only |
| `proposed_questions` | jsonb | `[{text, refs}]` |
| `dropped_count` | int | lines dropped by code |
| `withheld_refs` | jsonb | from ai-engine |
| `offered_text` | text | what filled the box |
| `prompt_version`, `model` | text | |
| `tokens_in`, `tokens_out` | int | |
| `cost_usd` | numeric | |
| `sent_comment` | FK ticket_comments, null, unique | set once |
| `edit_distance` | real, null | BR-F22-10 |
| `item_count`, `truncated`, `withheld_count` | | as F21's |
| `created_at` | timestamptz | |

`thresholds.yaml` `reply_draft:` (new `version`): `max_input_items`, `head_items`, `max_item_chars`,
`max_kb_passages`, `max_cues`, `max_similar`, `max_statements`, `max_questions`, `max_line_chars`,
`max_per_person_per_hour`, `link_window_minutes`.

`.env.example`: `REPLY_DRAFT_CLIENT_PROVIDER`, `REPLY_DRAFT_PROMPT_VERSION`, `REPLY_DRAFT_TEMPERATURE`
(ai-engine, compose `environment:`).

## h. API changes, tasks, events

### h.1 Routes

| Route | Permission | Agent tier | Service |
|---|---|---|---|
| `POST /api/tickets/{public_id}/reply-drafts` | the permission the public reply needs | `NONE` | `ReplyDrafts.write` |
| `GET /api/tickets/{public_id}/reply-drafts/{id}` | same | `NONE` | `ReplyDrafts.get` |
| existing comment and resolve routes | unchanged | unchanged | gain optional `reply_draft_id` |

ai-engine: `POST /v1/tickets/reply-draft` (`ReplyDraftRequest` / `ReplyDraftResponse`, in both services).

### h.2 Refusal codes

`reply_draft_off` (409), `ticket_in_review` / `ticket_in_triage` (409, the public reply's own checks),
`reply_draft_rate_limited` (429), `reply_draft_not_found` (404, reading another person's draft). Stored failures: `reply_draft_unavailable` (ai-engine unreachable), `reply_draft_model_failed`,
`reply_draft_unsupported`.

### h.3 Celery, events, notifications

None. The draft is written in the request, like F21.

## i. Impact on existing behaviour and regression tests

- A comment sent without `reply_draft_id` behaves exactly as today (`test_a_comment_without_a_draft_is_unchanged`).
- A link that fails BR-F22-09 never fails the send (`test_a_stale_draft_id_still_sends_the_comment`).
- `test_nothing_outside_f22_reads_a_reply_draft`: the import test, like F21's.
- `test_an_unticked_source_is_never_read`, `test_a_similar_ticket_the_resolver_cannot_read_is_not_sent`,
  `test_a_statement_citing_a_withheld_ref_is_dropped`, `test_no_route_or_task_sends_a_draft`.

## j. Acceptance criteria

- **AC-01** With only the thread, Draft fills the reply box with cited statements and questions; every statement's
  refs are thread refs.
- **AC-02** With KB ticked, a statement citing a KB passage cites an authorized page above the bar; unticked, no
  KB search runs.
- **AC-03** With Similar ticked on a ticket with no embedding, the draft is written and the box says similar
  tickets were not read, with the code.
- **AC-04** ai-engine down: the box shows `reply_draft_unavailable`, the ticket is unchanged, a `failed` row exists.
- **AC-05** Sending the drafted text unchanged stores edit distance 0; deleting it all and typing anew stores 1.
- **AC-06** Flag off: the button is hidden and the route refuses `reply_draft_off`.
- **AC-07** A ticket in review: refused `ticket_in_review`.

## k. Open questions (decided)

1. Grounding: the resolver ticks sources (KB, cues, similar tickets); the thread always. **Decided 2026-12-11.**
2. Similar tickets may be a source when ticked, masked resolution only; ADR-0078 amends ADR-0076 decision 1.
   **Decided.**
3. The draft always has statements and questions; the model decides the mix. **Decided.**
4. Statements cite or are dropped; questions need not cite. **Decided.**
5. Measured by the link from the sent comment: edit distance, then reopens and ratings. **Decided.**
6. The button is on the public reply box and the ResolvePanel message, not internal notes. **Decided.**
7. Flag on by default. **Decided** (ADR-0051, as F20 and F21).

Still open, not blocking: a report of edit distance, reopens and ratings (TODO after build); whether the console
assistant gets a draft tool (not in F22).

## l. Cross-feature rules this feature leans on

Masking on every comment (`comments.by_staff`), `Access.ticket_filter`, `KbArticle.is_authorized()` and
`retrieval.min_rerank_confidence`, `Ticket.stage()` (no public reply in review), the injection screen.

## m. Out of reach

Sending without a person; drafting from the requester's chat history or another requester's data beyond F20's
masked resolution text; a model judging its own draft; any model output reaching routing.

## n. Build order

1. Spec and ADR-0078 (this).
2. ai-engine: schemas, `ReplyDrafter`, `reply_draft.v1.md`, settings, route, tests.
3. core-api: DTOs, `AIEngineClient.reply_draft`, `domain/reply_draft.py` (input builder, keep rule, edit distance),
   `services/reply_drafts.py`, model and migration, thresholds, routes, the `reply_draft_id` link, flag, tests.
4. admin-console: toggles and Draft in `Activity.tsx` and `ResolvePanel.tsx`; `make types`.
5. Evals: golden threads and the suite (not run unless asked).
6. Docs: `architecture.md`, `status.md`, `TODO.md`.
