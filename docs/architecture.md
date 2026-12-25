# Architecture

How the pieces fit, who is permitted to do what, and the exact path a ticket takes. Assumes you have read [`glossary.md`](glossary.md).

---

## 1. The organizing principle

> The LLM produces **proposals**. Deterministic code makes **decisions**.

Nearly every structural choice follows from wanting that boundary to hold even as prompts, models, and retrieval all change underneath it. Three mechanisms enforce it, at three different levels:

| Level | Mechanism | What it prevents |
|---|---|---|
| Types | Every LLM field prefixed `proposed_` | Reading a suggestion as a conclusion at the point of use |
| Code | `router.py` is the only place a `Branch` is chosen, by a pure `Router` | A prompt change silently altering routing |
| Database | `ai-engine` connects as a `SELECT`-only role | A compromised or buggy AI service writing business data |

The third is the strongest, and it is why splitting `ai-engine` into its own service is worth the operational cost ([ADR-0004](adr/0004-split-ai-engine.md)). The boundary is enforced by Postgres grants, not by code review.

---

## 2. Services

```
┌──────────────────────────────────────────────────┐
│  web (Next.js)                                   │
│  /submit  /queue  /review/[id]  /dashboard  /kb  │
└───────────────────────┬──────────────────────────┘
                        │ REST · JWT · RBAC
┌───────────────────────▼──────────────────────────┐
│  core-api (Django + Ninja)   ← source of truth   │
│                                                  │
│  Masking ──► Incident ──► [ ai-engine ] ──►      │
│  Trust Scorer ──► Switch Router ──► HITL / act   │
│                                                  │
│  Owns: every write, every routing decision       │
└──────┬──────────────────────────────┬────────────┘
       │ Celery (idempotent)          │ read/write
┌──────▼───────────────┐   ┌──────────▼────────────┐
│  ai-engine           │   │  PostgreSQL + pgvector │
│  FastAPI + LangGraph │──►│  + pg_search (BM25)    │
│                      │ RO│  tickets, kb_chunks,   │
│  injection → retrieve│   │  ai_runs, audit_log…   │
│  → shortlist → rerank│   └────────────────────────┘
│  → category → infer  │   ┌────────────────────────┐
│                      │──►│  vLLM (self-hosted)    │
│                      │   │  chat/NER · embed ·    │
│  NO business writes  │   │  cross-encoder         │
│  NO routing decisions│   └────────────────────────┘
│                      │   ┌────────────────────────┐
│                      │──►│  Jev (hosted, TypeSafe)│
│                      │   │  rerank · category     │
└──────────────────────┘   │  masked text + KB only │
                           └────────────────────────┘
```

### Why these boundaries

**core-api owns all writes and all decisions.** It is the only service that can change business state. If you are adding a feature that decides something, it belongs here.

**ai-engine has no authority.** It returns its findings (`EngineSignals`) plus a proposal and nothing else; core-api adds the policy it knows itself (PII level, the KB page's authority, mass incidents) to make the `TrustSignals` its router reads. It was split out for four reasons, in ascending order of importance: dependency isolation (LangChain/LangGraph churn badly), differing scale profiles (RAM for models vs. I/O for API), independent deploys (change a prompt without restarting the gateway), and — the one that actually justifies the cost — **structural permission separation**.

**web is a thin client.** No business logic. Its TypeScript types are generated from core-api's schemas, so a schema change that breaks the frontend fails at build rather than in production.

---

## 3. Contracts

There is no shared schema package (ADR-0010). Each type is defined in the module that uses it, and the frontend's types are generated from core-api's. The ai-engine wire shapes exist once per service and must be changed in both.

| Types | core-api | ai-engine |
|---|---|---|
| `TicketIn` (`extra="forbid"`) | `apps/tickets/request_schema.py` | — |
| `TicketMasked` (`frozen=True`), the proposal union (no-runbook / runbook / insufficient-context), `RetrievalSignals`, `ClassificationSignals`, `EngineSignals`, `AIRunRequest` (with the `CategoryOption`s Jev chooses among, ADR-0049), `AIRunResponse`, the `/v1/embed`, `/v1/pii/detect` `/v1/tickets/brief` (F21) and `/v1/tickets/reply-draft` (F22) bodies | `infrastructure/dtos.py` | `schemas.py` (the HTTP bodies only); the ticket types in `graph/ticket.py`, the proposals in `graph/nodes/infer/proposals.py`, the signals in `graph/nodes/emit_signals/signals.py` |
| `PIILevel` | `apps/tickets/domain/patterns.py` | `graph/ticket.py` |
| `AgentTurnRequest`, `AgentTurnResponse`, `AgentLimits`, `AgentEarlierTurn`, `AgentStep`, `AgentStopReason`, `AgentChoice` (F15) | `infrastructure/dtos.py` | `schemas.py` (the HTTP bodies); the rest in `graph/agent_state.py` |
| `Branch`, `ReasonCode`, `ReviewQueue`, `RiskTier`, `KBArticleMeta`, `CategoryMeta`, `CategorySet`, `RoutingDecision` | `apps/tickets/domain/router.py` | — |
| `PolicySignals`, `TrustSignals` (ai-engine's findings plus core-api's policy; what the router reads) | `infrastructure/dtos.py` | — |
| `Thresholds` | `config/settings/base.py` | — |
| `ReviewAction`, `Verdict` · `UserRole` | `apps/review/models.py` · `apps/accounts/models.py` | — |

Two details worth understanding rather than just accepting:

**`TicketMasked` is `frozen=True`.** Once masked, no downstream code can alter the content. It carries `placeholder_keys` (`["[EMAIL_1]"]`) but never the values — looking those up requires the quarantine path, which is access-controlled and logged. A chat ticket also carries `prior_turns` (ADR-0034): up to six earlier *decided* turns of the same conversation and requester, as stored (masked), built by `Conversations.prior_turns` just before the call. They reach the draft and proposal prompts only; the router, the trust score and every gate see the new ticket alone.

**`LLMProposalEnvelope` is a discriminated union** on `proposed_intent`. Pydantic routes by lookup table rather than trying each variant, which is faster and produces errors pointing at the right variant. `InsufficientContext` is a legitimate member, not an error case: the model needs a sanctioned way to say "I don't know", because a model with no such exit will invent something instead.

---

## 4. The path of one ticket

### Stage 1 — Submission and masking (synchronous, in the request)

A ticket is opened by the chat agent's hand-off (`POST /api/agent/turns/{id}/ticket`,
ADR-0059) or a late reopen; both go through `ticket_intake` (ADR-0060 removed
`POST /api/tickets/submit`).

```
ticket_intake.submit / open_masked
   │
   ├─ Tier 1: regex scan
   │    └─ password / token / API key found?
   │         └─► BLOCK, alert security. No model is called. Stop.
   │
   ├─ Tier 2: LLM NER via ai-engine /v1/pii/detect (free-form PII regex can't catch)
   │    ├─ timeout or error?
   │    │    └─► pii_level = mask_failed  (never "assume clean")
   │    └─ spans cover more than masking.ner_max_share of the text?
   │         └─► pii_level = mask_failed  (still fully masked)
   │
   ├─ Merge overlapping hits, then replace them with numbered placeholders  [EMAIL_1], [PHONE_VN_1]
   ├─ Encrypt real values → pii_quarantine (AES-GCM, 72h TTL)
   └─ INSERT INTO tickets  ← the first DB write; only masked text
```

Masking is inline **on purpose**. Async masking would create a window where raw PII exists in the database or on the broker. Numbering is per-label so that "the same email appears twice" survives masking — that relationship is a real classification signal.

The two NER calls (subject, body) run concurrently: they are independent, and sequential calls would make the worst case two full timeouts deep inside a request a user is waiting on.

Tier 2 runs in ai-engine (ADR-0012), on the self-hosted chat model through its own `clients.ner` client, never the possibly-cloud `clients.chat`. This is the **one** place raw text enters ai-engine: `/v1/pii/detect` logs neither the text nor the model's reply, and a failure comes back as a 502 that core-api resolves to `mask_failed`. NER decodes greedily, so a ticket masks the same way every time.

Masking can also fail by removing too much. Everything after it, the injection detector included, sees only masked text, so an NER span over a whole sentence hides that sentence from all of them: it once hid an injection and, on another ticket, the request itself (`evals/HISTORY.md`, 2026-10-04 (2)). When NER's spans, beyond the regex hits, cover more than `masking.ner_max_share` of the ticket (`thresholds.yaml`), the ticket is `mask_failed` and goes to a human. Every span stays masked: dropping one could leak PII. `evals/suites/test_masking.py` measures how often NER over-masks.

### Stage 2 — Embedding and incident detection (Celery)

```
process_ticket(ticket_id)        acks_late=True, idempotency = {ticket_id}:{attempt}
   │
   ├─ customer lookup (Keystone) ── unreachable? ─► unavailable, audited, continue
   ├─ embed(subject + body)  ── unreachable? ─► HITL / embedding_unavailable
   ├─ find similar tickets in the last 15 min
   │
   ├─ count > baseline + 3σ AND ≥ min_count?
   │    └─► MASS INCIDENT: create parent, escalate, SKIP ai-engine entirely
   │
   └─ otherwise similar?
        └─► duplicate: link to original, inherit assignment, continue
```

The customer lookup stamps the ticket with its reporter's customer company (F17 §o, ADR-0048 decision 11): the customer row for the Keystone domain of the reporter's Keystone user, found by their Keycloak subject. Keystone is asked only when some customer exists and the reporter has a subject, and a re-run asks again only after `unavailable`. The router never reads the customer; F1's tier floor (`sla.tier_floor`) raises the starting priority at handoff.

The baseline is rolling and per-category, so "unusual" means unusual *for this organization and this category*, and `baseline_rate` is persisted on the incident so the decision stays explainable months later.

### Stage 3 — ai-engine (LangGraph)

```
injection ──► InjectionDetected ──► emit_signals   (zero tokens spent)
       │ InjectionClear
       ▼
   mask_guard ──► MaskFailed ──► emit_signals   (mask_failed or critical: no model
       │                                         sees text only the regex tier masked)
       │ Masked
       ▼
   draft_answer      the chat model writes the documentation passage it expects
                     would answer the ticket (HyDE, ADR-0021); steers retrieval
                     only, never shown, quoted or scored. Fails → 500 → HITL.
                     A chat follow-up's earlier masked turns (prior_turns,
                     ADR-0034) are context here and in infer only
       ▼
   hybrid_retrieve   vector top-20 on the ticket ∥ BM25 top-20 on the draft ∥
                     vector top-20 on the draft ──► RRF (k=60) ──► top-10 pages,
                     one chunk each (no BM25 on the ticket, ADR-0020)
       ▼
   candidate_pool    each page: its best-fused chunk + its 2 chunks nearest the
                     draft; the cross-encoder scores them against the TICKET,
                     plus linked pages' chunks nearest the draft, from the
                     seeds' associations in ASSOCIATION_SOURCE
                     (ADR-0014/0015/0018/0021) ──► pool, in cross-encoder order
       ▼
   rerank            Jev answers one choice question over the pool's top-15:
                     which passage fixes the problem, or none (ADR-0026)
                     ──► Jev's top-5 by probability, at most
                     RERANK_TOP_N_PER_PAGE from one page; ties keep the
                     cross-encoder's order. Also its choice and confidence.
                     each chunk keeps both: shortlist_score, rerank_score
       ▼
   classify_category Jev chooses the category (ADR-0017) among the active
                     categories core-api sends, each with its description
                     (ADR-0049): masked ticket + the top page's title if
                     above the floor, else no page. A yes/no score per
                     category adds extra tags beside it (ADR-0080)
       │
       ├─ EvidenceBelowFloor (Jev chose none, or its passages' total < retrieval.floor) ──► emit_signals   ← REFUSE BEFORE LLM
       │ EvidenceAboveFloor
       ▼
   select_fewshots   nearest few-shot examples by embedding, across categories
       ▼
   infer             LLM ──► JSON, schema-constrained: no_runbook,
                     runbook or insufficient_context (propose.v12)
       ▼                 (schema invalid → no retry; emit_signals, then HITL)
   emit_signals ──► terminal ──► END
```

Three properties are structural, not conventional:

1. **No node writes business data.** The graph returns signals and a proposal. All authority stays in core-api.
2. **Refuse-before-LLM.** Weak retrieval means the model is never invoked — cheaper *and* safer.
3. **No loop.** The graph is acyclic — every node runs at most once per ticket, so non-termination is impossible by construction. A schema-invalid proposal goes to a human, not back to the model.

Each node is a `BaseNode` subclass (`graph/build/node.py`) that uses the provider
singletons (`db`, `embedder`, `shortlister`, `reranker`, `classifier`, `clients.chat`) directly and reads
tunables from `core/config.py`. Its node name is derived from the class
name (`HybridRetrieveNode` → `hybrid_retrieve`), and a branching node reports
where it ended up as a domain `Outcome` from `decide()` — it never names its
successor. The generic `Edge`, `Graph` and `GraphBuilder` live in
`graph/build/`. `graph/triage.py` holds the topology (a list of routes from
each outcome of a node instance to the next instance) and `triage_graph`,
compiled once at import time from the instances each node module builds. `GraphBuilder.compile`
validates the routes at startup (every outcome routed, nothing unreachable)
and is the only place a node becomes a LangGraph string. `main.py` only
invokes `triage_graph`. See
[graph-node-architecture.md](graph-node-architecture.md).
Models are reached through two layers. The clients in
`core/providers/clients.py` are the lower one and own each server's protocol:
`VLLMClient` has `embed()`, `rerank()` and `complete_json()`, `JevClient` has
`choose()` (one choice question), and each builds its request and validates the reply against a
Pydantic DTO from `core/providers/dtos.py`. `ChatClient` does triage chat through `complete()` (LangChain;
`ChatClient.for_provider` builds it, through `on_vllm`, `on_openai` or `on_deepseek`). The providers
(`core/providers/embeddings.py` and `pii.py`, and the shortlister, the reranker
and the category classifier beside their nodes in `graph/nodes/candidate_pool/`,
`graph/nodes/rerank/` and `graph/nodes/classify_category/`)
are the upper one and
own their tasks: the vector width pgvector needs, PII-safe errors, which
answer is the score.
They call the client objects `core/providers/clients.py` builds from config at
import time (`embed`, `rerank`, `ner`, `chat`, and `jev` for the hosted Jev), one per server. `StubEmbedder` and `LexicalShortlister` are
offline alternatives for CI that talk to no server. Nodes depend on the `Embedder`
and `Shortlister` base classes and on `ChatClient`, never on a provider class. The database client
has one implementation and no base class:
nodes take `SqlAlchemySessionSource` from `core/db/client.py`.

The bottoms of `core/providers/embeddings.py` and
`graph/nodes/candidate_pool/shortlister.py` are the only
places `EMBEDDING_PROVIDER` and `SHORTLIST_PROVIDER` are read, and
`core/db/client.py` builds the single `db`. ai-engine's self-hosted models run
on vLLM — embeddings and rerank always, chat by default —
over its OpenAI-compatible APIs (ADR-0009). ai-engine is the only vLLM client
(ADR-0012): core-api gets its PII detection and embeddings from ai-engine's
`/v1/pii/detect` and `/v1/embed`, through `infrastructure.ai_engine.AIEngineClient`.
Selection happens once at startup and an
unrecognized value is fatal — a typo used to fall through to the lexical
shortlister, whose scores are a different calibration from the cross-encoder's
(ADR-0005). Whatever the shortlister, the score thresholds read is Jev's
(ADR-0015, ADR-0026): `retrieval.floor` arrives per request in `AIRunRequest` for the
refuse-before-LLM check, and core-api's router compares the same floor with
`RetrievalSignals.rerank_total`, the probability Jev gives the passages
together, and refuses when Jev chose none (ADR-0026, amended 2026-10-14).

Two constraints on anything added here: `main.py` builds the graph at uvicorn
import time, so no constructor may open a socket or load a model — every model
is served by vLLM; and `analyze` is a sync `def`, so node instances
are shared across FastAPI's threadpool and must be read-only after
construction.

### Stage 4 — Scoring and routing (core-api)

```
EngineSignals (from ai-engine)
   + policy core-api knows: PII level, its own KB read, mass incident
   = TrustSignals                          ← pipeline.trust_signals()

TrustSignals ──► Router(thresholds).route(signals, proposal, kb, categories)   ← pure

   HARD GATES, in this order — the order is load-bearing
     injection            ──► BLOCK    + alert security
     pii_level = critical ──► BLOCK    + alert security
     mass_incident        ──► ESCALATE   (before any duplicate logic)
     pii_level = mask_fail──► BLOCK    + alert security (ADR-0066)
     agent saw an attack,
     or a masking problem ──► BLOCK    + alert security (the agent's reason)

   RunbookProposal        ──► AUTO_ROUTE like any ticket; the runbook is
                              a suggestion the resolver may run (ADR-0072)
   a proposal kind with no branch ──► HITL (schema_invalid)

   EVERYTHING ELSE        ──► AUTO_ROUTE to Jev's category (ADR-0017); to the
                              fallback team when there is none to use, or to
                              a person when it or an extra tag is not
                              is_routable (tag_not_routable, or the first
                              doubt below)

   The first doubt that applies is recorded as the reason and changes
   nothing else (ADR-0066):
     a failed agent hand-off        its agent_* reason
     category set unusable, or Jev's choice not in it
                                    category_set_invalid (ADR-0049)
     retrieval < floor              retrieval_below_floor (before the schema
                                    check: no LLM ran)
     no/invalid proposal            schema_invalid
     insufficient_context           insufficient_context (ADR-0071)
     Jev's confidence < min         tag_low_confidence
     none                           all_checks_passed
```

`Router` is built from thresholds passed in, rather than importing them. That is what makes every branch testable without a database, a model, or a network — and it lets the exact thresholds in force be snapshotted into `routing_decisions.thresholds_used`, so a post-incident analysis months later can recover what the bar actually was at the time.

### Stage 5 — Execute or queue

```
persist RoutingDecision (with the threshold and rollout snapshots)

branch's flag off      ──► enqueue HITL; record what WOULD have happened
flag on, or no flag    ──► execute the decision
```

A branch acts exactly when its rollout flag is on (ADR-0051): `auto_route`
has its flag, and `hitl`, `block` and `escalate` have none. Every
flag starts on. Whether a decision was held back is read off its branch and
its `rollout_snapshot` (`RoutingDecision.was_held_back()`); nothing else
stores it. A ticket escalated into a confirmed incident is attached at once,
with no flag.

The same `route()` runs either way. That identity is the whole point: a held-back decision describes the real behavior, with no divergence introduced by a separate code path.

No decision waits for the requester: every chat ticket is an agent hand-off the person already asked for (ADR-0060).

### Stage 6 — The lifecycle after triage (ADR-0028)

Staff see a ticket in one of three stages, chosen by core-api (`Ticket.stage()`):
**review** (still `new`, or a review is open), **work**, and **resolve** (resolved).
During review a person's moves and public replies are refused with
`ticket_in_review`; staff notes, forced moves and system moves still pass. Each
allowed move carries the field rules it needs and whether it is the usual one, and
a move may carry field values and a public reply, saved together with it or not at all.

Every status above is a status of the ticket's **workflow** (`apps/lifecycle`).
The pipeline's statuses (`new`, `pending_review`, `auto_routed`, …) are reserved
in every workflow, and only `lifecycle.system_move` enters them: recorded as a
transfer, never refused, no rules, no actions. After triage a person moves the
ticket through the workflow's own statuses (`POST /api/lifecycle/tickets/{id}/move`).
Every ticket starts in the default workflow. At handoff, after an automatic
route, a block, an escalation or a reviewer's decision (ADR-0061), it moves
into the workflow chosen for it at
the same pipeline status (`lifecycle.enter_handoff_workflow`, a system move
with no rules or actions): the workflow of the most specific active trigger
matching its category, its latest routing decision's branch and the priority
the SLA clocks set (ADR-0058), else the default. Two workflows' triggers never
tie: a change that would leave a tie is refused. A handoff with no category
and no matching trigger leaves it where it is, and the audit row names what
chose (`selected_by`). Four workflows ship with their triggers (ADR-0061):
Security (blocked and security-category tickets), Mass incident (escalated),
High priority (P1, P2) and Human-reviewed (`hitl`), in that precedence.
A `strict` workflow allows only its transitions. A transition's rules check
the ticket's custom field values, and its `before` actions (webhook, n8n,
approval) must succeed before the status changes. Status `enter` actions and
`after` actions run on Celery once the move is committed. A failed transfer
is listed at `GET /api/lifecycle/transfers/failed` for a person to retry.

### Stage 7 — Runbook plans after the handoff cues (ADR-0079)

When a ticket's handoff cue run finishes, `Intentions.on_handoff_cues` queues
`plans.consider` on the `infra` queue. It reads the
run's stored cue evidence as **verified beliefs** (`plans/domain/beliefs.py`),
never anything a model wrote, and calls the pure `select`: the fixed guards
first (open ticket at its first hand-off, no security hold, no mass incident, cues
read within `plans.max_cue_age_minutes`; on the resource: the reporter picked or named
it, no fault, host up, not turned off by someone within `plans.stop_lookback_days`, no
run within `plans.recent_run_minutes`; ADR-0083), then the one live plan whose goal and whole context hold on one resource,
with every belief a kind of value the plan was approved on (`Plan.covered`). Two picks are none. Shadow plans only
record an intention, whether `runbook_auto` is on or off; the flag gates only
the live act, which also needs the person who turned the plan live to be
active and to still hold `runbooks:execute` and `infra:operate`. A live one records its intention, then sends one change
through `InfraChanges.for_plan` (the reporter's projects, in the name of the
person who turned the plan live). `plans.recheck_delay_seconds` later a system
re-check (`Cues.plan_recheck`) reads the cues again; only `cleared` on the
goal's cue succeeds. Anything else is a `runbook_*` reason, an internal comment
and a `plan.needs_person` notice (assignee, team lead, the person who turned the
plan live). A plan never resolves or moves the ticket.

```
handoff cues done ─► guards ─► select(plans, beliefs) ─► intention ─► one change
                        │ fail        │ none / two                        │
                        ▼             ▼                                   ▼
                    nothing      nothing (audited if two)     re-check ─► cleared? ─► succeeded
                                                                          └─ else ─► person told
```

---

## 5. Data model

Tables mirror the spec's DDL exactly (same names, via `db_table`).

| Table | Holds | Notable |
|---|---|---|
| `tickets` | Masked text only | `category` written **only** by the router |
| `ticket_embeddings` | Vectors | Split out so re-embedding never locks the main table |
| `pii_quarantine` | Encrypted real values | AES-GCM, key outside the DB, hard 72h TTL |
| `pii_access_log` | Every raw-PII read | Reason code and a 10–500 character reason, masked by the regex tier; written in the decrypt's transaction by `PiiReveal.reveal()`; append-only (trigger, `infra/migrations/sql/0007`) |
| `kb_articles` | KB + **answer authority** (what the agent's search may show) | DB `CHECK`: the flag cannot be true without a named approver |
| `kb_chunks` | Chunks + embedding | HNSW index; pg_search BM25 index on content + section title (ADR-0013) |
| `kb_authority_log` | Every authority change | Append-only, reason required |
| `ai_runs` | One row per AI attempt | Signals, proposal, cost, `degraded_reason` |
| `routing_decisions` | One row per decision | Includes `thresholds_used` snapshot |
| `review_items` / `review_decisions` | HITL queue and outcomes | Captures *why*, not just what |
| `eval_candidates` | Auto-created on override | The free-label loop |
| `incidents` | Mass-incident parents | `baseline_rate` for explainability |
| `audit_log` | Everything | `REVOKE UPDATE, DELETE` — append-only enforced by Postgres |

Constraints that encode policy rather than data integrity:

```sql
-- Auto-reply cannot be enabled without an identifiable human approver
CHECK (auto_reply_allowed = false OR approved_by IS NOT NULL)

-- The audit log is append-only at the database level, not by convention
REVOKE UPDATE, DELETE ON audit_log FROM app_user;

-- ai-engine physically cannot write business tables
GRANT SELECT ON kb_articles, kb_chunks, fewshot_examples TO ai_engine_ro;
-- link expansion reads it (ADR-0018); the offline entity-graph build
-- replaces its own rows (ADR-0025). Triage writes nothing.
GRANT SELECT, INSERT, DELETE ON kb_article_associations TO ai_engine_ro;
-- KB editors' overrides apply in link expansion; the `--pending` build
-- closes the rebuild requests it answers (ADR-0037).
GRANT SELECT ON kb_association_overrides TO ai_engine_ro;
GRANT SELECT ON kb_graph_rebuild_requests TO ai_engine_ro;
GRANT UPDATE (state, done_at, build_id) ON kb_graph_rebuild_requests TO ai_engine_ro;
```

---

## 6. Failure behavior

Every degradation resolves toward a human. A user waiting longer is acceptable; a user receiving a confident wrong answer is not.

| Failure | Response |
|---|---|
| LLM unreachable, timed out or erroring | No retry → HITL, `all_llm_down` |
| Embedding unavailable | The fallback team, `embedding_unavailable` |
| The customer lookup fails (Keystone down, or any other error) | No customer and no tier floor: `customer_lookup = unavailable`, audited `customer_lookup_failed`, shown on the ticket page. Triage goes on; routing never reads the customer (ADR-0048 decision 11) |
| Retrieval query, cross-encoder or Jev fails (reranking or the category) | ai-engine raises, answers 500 → the fallback team, `ai_engine_unavailable`. No fallback to another score scale or to the LLM's category |
| ai-engine down | Tickets still accepted; all to the fallback team, or to security when masking failed too — **fail open toward people** |
| Worker dies mid-task | `acks_late` + idempotency key; redelivery cannot double-send |
| Daily cost ceiling exceeded (core-api) | AI off for the day; everything to the fallback team |
| The active categories are unusable (no security category, or a blank description) | ai-engine is not called; the router's earlier gates still decide, else the fallback team, `category_set_invalid` (ADR-0049) |

On every row that reaches a decision the router's hard gates decide first, on the ticket's own PII level and agent hand-off reason (`Router.degraded`): a critical-PII ticket is still blocked with a security alert, a mask-failed one is blocked too, and a hand-off keeps its reason. The row's reason code applies only when no gate fails. A mass-incident short-circuit is routed on the same signals, so a critical-PII ticket in an incident is blocked too; a mask-failed or hand-off one escalates with the incident, in the gates' order.

Two timeout budgets exist per model call, and the distinction matters: **connect** is short (3s) because an unreachable provider is knowable immediately, while **read** is long (120s) because a cold model load legitimately takes 15–20s. Collapsing them means an unreachable provider burns the full read budget — which, since masking is inline, is a user watching a spinner.

---

## 7. Where to make a change

| To change… | Go to |
|---|---|
| Which pages the agent may answer from | `kb_articles.auto_reply_allowed` and its text hash, and `retrieval.min_rerank_confidence` — **not** the prompt |
| How a branch is chosen | `router.py` (and add branch tests) |
| What the model is asked | `ai-engine/core/prompts/*.md` — versioned, and eval-gated like code |
| What Jev is asked | `ai-engine/core/prompts/*.json` (`rerank_choice.v*`, `category.v*`) — versioned and eval-gated the same way |
| What counts as PII | `apps/tickets/domain/patterns.py` (regex) or ai-engine's NER prompt `core/prompts/pii_ner.v*.md` |
| How relevance is judged | ai-engine `graph/nodes/retrieve/`, `graph/nodes/candidate_pool/` (shortlister), `graph/nodes/rerank/` (Jev) |
| How the category is chosen | ai-engine `graph/nodes/classify_category/` (Jev's question, `category.v3` instructions), the categories' descriptions in `ticket_categories` (ADR-0049), `classification.min_confidence` in `thresholds.yaml` |
| What a reviewer sees | `TrustSignalsPanel.tsx`, `ReviewForm.tsx` |
| Any tunable number | `thresholds.yaml`, nowhere else |

See [`development.md`](development.md) for the mechanics.
