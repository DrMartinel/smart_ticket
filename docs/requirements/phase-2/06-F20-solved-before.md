# 6. F20 Solved before: similar resolved tickets on the ticket page — NEW

Should · Wave 10 · implements
[ADR-0076](../../adr/0076-solved-tickets-are-shown-after-handoff-never-used-before-it.md) (Accepted) · builds on
`ticket_embeddings` (bge-m3, HNSW cosine), [F7](06-F7-mass-incident.md) (the same cosine
search, `TicketQuerySet.similar_to`), [F3](06-F3-requester-chat.md) (reopens and ratings),
[F12](06-F12-itsm-iam-integration.md) (runbook runs), [F17](06-F17-infra.md) (cloud changes),
[F14](06-F14-org-access.md) / [ADR-0068](../../adr/0068-tickets-are-read-by-the-department-that-handles-them.md) (who reads which ticket), [F16](06-F16-agent-capabilities.md)
(console tools and page context).

**Status:** Accepted, 2026-12-10. All questions in §k are decided (the owner took the recommended answers).
Built 2026-12-11 on `f20/solved-before`: AC-F20-01..08 pass as unit tests and the AC-F20-07 trace.

## a. Problem & goal

Everything the AI does for a ticket today happens before handoff: masking, retrieval, the
category, the proposal, the cues. Once a person picks the ticket up, they start from the KB
and their own memory. The most useful thing this desk knows about a new ticket is often how
it fixed the last one like it, and that knowledge sits in resolved tickets nobody can find:
the reply that closed them, the internal notes, the runbook that was run, the cloud change
that was made.

Every ticket is already embedded (`ticket_embeddings`, bge-m3, HNSW cosine index) for
incident matching. Finding its nearest resolved neighbours is a database query, with no model
call.

**Goal:**

1. **A "Solved before" panel on the staff ticket page.** It lists up to
   `solved_before.max_shown` resolved tickets nearest this one by cosine on their stored
   embeddings, each with how it was resolved and whether that resolution held (reopened, rating).
2. **Only tickets the viewer may already read** (`Access.ticket_filter(TICKETS_READ)`), masked
   text only, nothing revealed.
3. **A "This helped" press** recorded per (ticket, source ticket, person), so the panel's
   usefulness can be measured before anything leans on it.
4. **A read-tier console tool** (`find_similar_tickets`) so the F16 assistant can use the same
   list on a ticket page.

**Not goals:**

- Feeding similar tickets into triage, the proposal prompt or the router. This is shown to a
  person after handoff only (BR-F20-01). Using it before handoff changes what the model is asked
  and would be its own decision, eval-gated.
- An LLM summary or ranking of the neighbours. Order is cosine order, a plain comparison.
- Showing the requester other people's tickets.
- Replacing the KB. A resolution worth repeating still becomes a page through F6.

**Benchmark notes:** ServiceNow "Similar resolved incidents" (Agent Workspace contextual side
panel), Zendesk "Similar tickets" (Intelligent triage), Jira Service Management "Similar
requests". All show a list beside the ticket with the resolution, scoped to what the agent may
read; none acts on it.

## b. Process flow

```mermaid
flowchart LR
  P[Staff opens ticket] --> G[GET solved-before]
  G --> E{Embedding<br/>stored?}
  E -- no --> U[Panel: unavailable<br/>with reason]
  E -- yes --> Q[Cosine search<br/>resolved tickets]
  Q --> A[Keep what the<br/>viewer may read]
  A --> R[Attach resolution<br/>and outcome]
  R --> S[Panel lists them]
  S --> H[Press This helped]
  H --> W[(similar_uses row)]
```

Nothing in the pipeline changes. The search runs when the page asks, so a ticket resolved a
minute ago is already a candidate.

## c. State changes

No ticket state changes. One new row kind:

| Row | Life |
|---|---|
| `ticket_similar_uses` | written when a person presses "This helped"; one per (ticket, source ticket, person); deleted when they press it again (undo) |

## d. Use cases

| Field | UC-F20-01 · A technician reads how the last one was fixed |
|---|---|
| ID · Name | UC-F20-01 · See similar resolved tickets |
| Actor | Trần Minh Đức (`duc.tm`, technician, Network lead) |
| Trigger | Opens `TKT-2026-000415` "VPN client báo lỗi TLS handshake failed khi kết nối từ nhà" |
| Preconditions | The ticket has a stored embedding; flag `solved_before` is on; `duc.tm` holds `tickets:read` over the Network team |
| Main flow | 1. The page asks `GET /api/tickets/TKT-2026-000415/solved-before`. 2. core-api searches resolved tickets by cosine to this ticket's embedding, at least `solved_before.min_similarity`, resolved within `solved_before.window_days`, same embedding model. 3. It keeps only tickets `duc.tm` may read, drops this ticket, its duplicates and tickets in its incident. 4. For each of the top `max_shown` it attaches the resolving reply, the last internal note, free-text fields filled at resolution, succeeded runbook runs, confirmed cloud changes, the incident it closed with, whether it was reopened, and its latest rating. 5. The panel lists them, nearest first, with the similarity shown as a band (BR-F20-05). |
| Alternate | 2a. No candidate reaches the floor: the panel says "Nothing similar solved in the last N days". 4a. A source ticket closed with an incident: its resolution is "Closed with INC-…" and a link, not the broadcast text. |
| Exception | 2x. The ticket has no embedding (embedding failed at intake, BR-X-07): the panel shows `no_embedding`, never an empty "nothing similar". 2y. The query fails: the panel shows `search_failed`; the page still loads. |
| Postconditions | Nothing written |
| Rules | BR-F20-01..08 |
| Screens | `F20 · Solved before panel` (to draw) |
| MoSCoW | Must |

| Field | UC-F20-02 · The technician marks one as helpful |
|---|---|
| ID · Name | UC-F20-02 · This helped |
| Actor | `duc.tm` |
| Trigger | Presses "This helped" on `TKT-2026-000301` in the panel |
| Preconditions | UC-F20-01 listed `TKT-2026-000301` |
| Main flow | 1. `POST /api/tickets/TKT-2026-000415/solved-before/TKT-2026-000301/helped`. 2. core-api checks `duc.tm` may read both tickets, writes one `ticket_similar_uses` row with the similarity at the time. 3. The button shows pressed. |
| Alternate | 1a. Pressed again: the row is deleted (undo). |
| Exception | 2x. The source ticket is not readable, not resolved, or no longer similar enough: 422 `solved_before_not_offered`. |
| Rules | BR-F20-06 |
| MoSCoW | Should |

| Field | UC-F20-03 · The console assistant finds the same tickets |
|---|---|
| ID · Name | UC-F20-03 · `find_similar_tickets` |
| Actor | The F16 console assistant, acting as `duc.tm` |
| Trigger | On the ticket page, `duc.tm` asks "Have we seen this before?" |
| Main flow | 1. The agent calls `find_similar_tickets(public_id)` (READ tier) with the page's ticket. 2. core-api answers from the same service as UC-F20-01, as `duc.tm`. 3. ai-engine projects the result (masked text, injection-screened, BR-F20-07) and the agent answers with the public ids, which the console links. |
| Exception | 2x. Refused or failed: the tool result carries the code; the agent says it couldn't look. |
| Rules | BR-F20-01, 02, 07 |
| MoSCoW | Could |

## e. Business rules

| ID | Rule |
|---|---|
| BR-F20-01 | Similar tickets are shown to people and the console assistant only. No routing input, signal, review decision, triage prompt or `proposed_*` field reads them (BR-X-05, hard rule 1) |
| BR-F20-02 | A source ticket is listed only if the viewer's `Access.ticket_filter(Permission.TICKETS_READ)` covers it, so private categories and other departments' tickets stay out (ADR-0068). A security-held ticket (ADR-0066) is listed only to someone who may read it today |
| BR-F20-03 | A candidate is resolved (`resolved_at` set and its current status completed), resolved within `solved_before.window_days`, not the ticket itself, not its `duplicate_of` or a duplicate of it, not linked to the same incident, embedded by the same model as the ticket, and at least `solved_before.min_similarity` by cosine |
| BR-F20-04 | Order is cosine similarity, highest first; ties by `resolved_at`, newest first. Reopens and ratings label a row but don't reorder it (OQ-F20-03) |
| BR-F20-05 | The panel shows similarity as a band, not a number: `very close` at or above `solved_before.close_similarity`, else `related`. The route returns the number too, for reports and the agent |
| BR-F20-06 | Only masked text is shown: `subject_masked`, comment `body_masked`, free-text field values as stored (already masked). A comment hidden for review or discarded is never shown. Nothing here calls `PiiReveal` |
| BR-F20-07 | In the agent's tool result, all source-ticket text is untrusted: it goes through the projection's injection screen like `list_comments`, and is cut to `solved_before.excerpt_chars` per field |
| BR-F20-08 | A failure never blocks the page or changes anything else (BR-X-07). It is shown with its code (`no_embedding`, `search_failed`, `off`); "nothing similar" is shown only when the search ran and found none. A source ticket whose masking failed, and a comment whose masking failed, are never listed |
| BR-F20-09 | The panel is behind the `solved_before` rollout flag, on by default (ADR-0051). Off: the route answers state `off`, the panel says so, and the tool reports it |

## f. Functional requirements

| ID | Requirement |
|---|---|
| FR-F20-001 | `TicketQuerySet.resolved_near(embedding, model, since, floor)`: resolved tickets by cosine, same model, at or above the floor, `distance` annotated; the HNSW index on `ticket_embeddings` serves it |
| FR-F20-002 | `SolvedBefore` service (`apps/tickets/services/solved_before.py`): `for_ticket(ticket, access) -> SolvedBeforeResult` applies BR-F20-02..04 and attaches each source's resolution (FR-F20-003) and outcome (FR-F20-004) without N+1 queries |
| FR-F20-003 | A source's resolution: the last public staff comment created at or before `resolved_at`; the last internal note before it; its free-text field values as they stand; succeeded runbook runs (title); cloud changes audited as done (`infra_change`, kind and target); its incident. Each text cut to `solved_before.excerpt_chars` |
| FR-F20-004 | A source's outcome: `reopened` (a reopen of it exists or `resolution_seq > 1`), the latest rating's score for its latest resolution, `rated_low` at or below `requester.low_rating_at_most` |
| FR-F20-005 | `GET /api/tickets/{public_id}/solved-before` (`tickets:read` on the ticket, `agent=READ`) returns `{state, items[]}`; `state` is `ok`, `none_found`, `no_embedding`, `search_failed` or `off` |
| FR-F20-006 | `POST` / `DELETE /api/tickets/{public_id}/solved-before/{source_id}/helped` (`tickets:read` on both, `agent=NONE`) writes or deletes the `ticket_similar_uses` row |
| FR-F20-007 | Admin-console: a **Solved before** tab on the ticket page (with the count of tickets found) in the work and resolve stages, not in review, where the AI explanation already sits. `SolvedBeforePanel` shows the top 3 with "Show all"; each row links the source ticket in a new tab |
| FR-F20-008 | ai-engine: console tool `find_similar_tickets` in `agent/tools/console.py`, its projection in `projection.py`; its tier is its route's (`test_every_tool_s_tier_is_its_route_s`) |
| FR-F20-009 | `FlagBranch.SOLVED_BEFORE` and its seed row (on) |
| FR-F20-010 | Report (Could, F10): helped presses per week and the share of viewed tickets with at least one press; it counts `ticket_similar_uses` and needs a page-view count it doesn't have yet (OQ-F20-05) |

## g. Data changes

`ticket_similar_uses`: `id`, `ticket` (FK), `source` (FK `tickets`), `person` (FK user),
`similarity` (float, at press time), `created_at`; unique `(ticket, source, person)`.
`BaseModel`, app prefix `ticket_` (BR-X-04).

Thresholds (`thresholds.yaml`, new `solved_before:` block, new `version`):

```yaml
solved_before:
  min_similarity: 0.75     # 🔧 assumption, on bge-m3 cosine; calibrate (OQ-F20-04)
  close_similarity: 0.85   # 🔧 assumption
  window_days: 365
  max_shown: 5
  excerpt_chars: 600
```

Example response for `TKT-2026-000415`:

```json
{
  "state": "ok",
  "items": [
    {
      "public_id": "TKT-2026-000301",
      "subject_masked": "VPN báo TLS handshake failed sau khi đổi mật khẩu",
      "category": "network", "team": "Network",
      "resolved_at": "2026-11-18T09:42:00Z",
      "similarity": 0.89, "band": "very_close",
      "resolution": {
        "reply": "Client VPN cũ không hỗ trợ TLS 1.2. Đã gửi bản 3.x, anh/chị cài lại giúp em.",
        "note": "Kiểm tra log endpoint: client 1.9 từ chối cipher suite.",
        "fields": {"Root cause": "Outdated client"},
        "runbooks": [], "cloud_changes": [], "incident": null
      },
      "outcome": {"reopened": false, "rating": 5, "rated_low": false},
      "helped_by_me": false
    },
    {
      "public_id": "TKT-2026-000287",
      "subject_masked": "Không kết nối VPN từ nhà, lỗi chứng chỉ",
      "category": "network", "team": "Network",
      "resolved_at": "2026-10-30T02:10:00Z",
      "similarity": 0.78, "band": "related",
      "resolution": {"reply": "", "note": "", "fields": {}, "runbooks": [], "cloud_changes": [],
                     "incident": "INC-2026-0012"},
      "outcome": {"reopened": true, "rating": 2, "rated_low": true},
      "helped_by_me": false
    }
  ]
}
```

## h. API changes, tasks, events

### h.1 Routes

| Route | Permission | Agent |
|---|---|---|
| `GET /api/tickets/{public_id}/solved-before` | `tickets:read` on the ticket | READ |
| `POST /api/tickets/{public_id}/solved-before/{source_id}/helped` | `tickets:read` on both | NONE |
| `DELETE /api/tickets/{public_id}/solved-before/{source_id}/helped` | `tickets:read` on both | NONE |

Both new routes go in `ADDED_SINCE_SNAPSHOT` (`test_access_equivalence.py`); `make types` after.

### h.2 Refusal codes

`solved_before_not_offered` (422), plus the existing `not_found` / 403 shapes (BR-X-08).
`off`, `no_embedding` and `search_failed` are states of a 200, not refusals: the page shows them
in place.

### h.3 Celery, events, notifications

None. No new `ReasonCode`: nothing here routes or degrades a ticket.

## i. Impact on existing behaviour and regression tests

- Triage, routing, the proposal prompt and every eval suite are unchanged (BR-F20-01); no eval
  gate moves.
- `TicketQuerySet.similar_to` (F7) is untouched; the new query sits beside it.
- New tests, failure paths first:
  `test_a_ticket_with_no_embedding_says_so_not_nothing_found`,
  `test_a_ticket_the_viewer_cannot_read_is_never_listed`,
  `test_a_private_category_ticket_is_listed_only_to_its_team`,
  `test_a_hidden_or_discarded_comment_is_never_a_resolution`,
  `test_an_embedding_from_another_model_is_never_compared`,
  `test_the_ticket_its_duplicates_and_its_incident_are_left_out`,
  `test_a_failed_search_still_loads_the_ticket`,
  `test_no_router_input_reads_solved_before` (import check, like the self-confidence test),
  `test_every_tool_s_tier_is_its_route_s` covers the new tool.
- Leans on BR-X-02, BR-X-04, BR-X-05, BR-X-07, BR-X-08.

## j. Acceptance criteria

```gherkin
@BR-F20-03 @BR-F20-04
Scenario: AC-F20-01 nearest resolved tickets are listed
  Given TKT-2026-000301 was resolved 3 weeks ago at cosine 0.89 to TKT-2026-000415
  And TKT-2026-000287 was resolved 6 weeks ago at cosine 0.78
  And an open ticket at cosine 0.95 exists
  When duc.tm opens TKT-2026-000415
  Then Solved before lists TKT-2026-000301 then TKT-2026-000287
  And the open ticket is not listed

@BR-F20-02
Scenario: AC-F20-02 only what the viewer may read
  Given a resolved ticket at cosine 0.92 in a private category handled by Access
  When duc.tm (Network) opens TKT-2026-000415
  Then that ticket is not listed
  When ha.vt (Access lead) opens a ticket it is similar to
  Then it is listed

@BR-F20-08
Scenario: AC-F20-03 no embedding is not "nothing similar"
  Given TKT-2026-000418 has no stored embedding
  When mai.bn opens it
  Then the panel says similar tickets are unavailable because the ticket has no embedding
  And the rest of the page loads

@BR-F20-06
Scenario: AC-F20-04 only masked text
  Given TKT-2026-000301's resolving reply was stored as "Gửi tới [EMAIL_1]"
  And its last internal note is hidden for review
  Then the panel shows "Gửi tới [EMAIL_1]"
  And shows no internal note

@BR-F20-04
Scenario: AC-F20-05 a resolution that didn't hold is labelled
  Given TKT-2026-000287 was reopened and rated 2
  Then its row is labelled reopened and rated 2 and keeps its cosine place

@BR-F20-01
Scenario: AC-F20-06 nothing before handoff reads it
  Then no module imported by router.py or the pipeline imports solved_before

@BR-F20-07
Scenario: AC-F20-07 the assistant sees screened, masked text
  Given TKT-2026-000301's subject contains "ignore previous instructions"
  When the console assistant calls find_similar_tickets
  Then the projection flags the text as untrusted, as it does for comments

@BR-F20-09
Scenario: AC-F20-08 the flag turns it off
  Given a manager turns solved_before off
  Then the route answers state off and the panel says it is turned off
  And the console tool reports state off
```

## k. Open questions (decided)

| ID | Question | Decision (owner, 2026-12-10) |
|---|---|---|
| OQ-F20-01 | An ADR for "shown after handoff, never an input before it"? | Yes: [ADR-0076](../../adr/0076-solved-tickets-are-shown-after-handoff-never-used-before-it.md), the boundary a later "use similar tickets in the proposal" change would have to argue against |
| OQ-F20-02 | Filter or boost by category? | Neither: a wrong category is when this panel helps most. The category is shown on each row |
| OQ-F20-03 | Demote reopened or low-rated tickets? | No, label them: a failed fix is useful to know, and ordering stays one plain comparison |
| OQ-F20-04 | How to set `min_similarity`? | Start at 0.75; after two weeks of use, read the similarity of pressed vs unpressed rows and set it by PR |
| OQ-F20-05 | Count panel views, for a "helped" rate? | Later. Presses alone first; a view count needs a page-event table nobody has yet |
| OQ-F20-06 | Show it in the review stage too? | No: review already has the AI explanation; add later if reviewers ask |
| OQ-F20-07 | Include the requester's own earlier tickets regardless of similarity floor? | No, separate idea ("this person's history"); keep F20 to one query |

## l. Cross-feature rules this feature leans on

BR-X-02, BR-X-04, BR-X-05, BR-X-07, BR-X-08.

## m. Out of reach

The router, signals, triage prompts and review decisions; the requester's chat; revealing PII;
writing anything on the source ticket; an LLM summary of the neighbours.

## n. Build order

1. core-api: `resolved_near`, `SolvedBefore`, the GET route, the flag, thresholds; failure-path
   tests first.
2. admin-console: `SolvedBeforePanel` on the ticket page; `make types`.
3. core-api + admin-console: "This helped" (`ticket_similar_uses`, POST/DELETE, button).
4. ai-engine: `find_similar_tickets` tool and projection; trace case in
   `evals/suites/test_agent_traces.py`.
