# TODO

Outstanding work, ordered by priority. Each item states why it matters and what "done" looks like, so it can be picked up without re-deriving the context.

Status of what already works is in [`status.md`](status.md); these are its open gaps made actionable. Update both together.

---

## 1. ~~Implement the PII quarantine read path + access log~~ (done 2026-10-17, phase 2 F5)

Done: `POST /api/tickets/{public_id}/quarantine/reveal` and the security-only access log (`/api/pii/access-log`, `.csv`). See `docs/status.md` §3.1. The original item follows.

**Priority:** High · **Blocks:** the `pii_verify` review queue · **Spec:** §3.1

### Problem

The **write** half of PII quarantine is complete — masking encrypts raw values with AES-GCM into `pii_quarantine` (72 h TTL) on submit. The **read** half does not exist:

- `crypto.decrypt()` is defined but never called from anywhere.
- The `PiiAccessLog` model exists but nothing ever writes a row.
- There is no endpoint to reveal a quarantined value.

Spec §3.1 is unambiguous: *"Mỗi lần đọc PII raw là một dòng log. Không có ngoại lệ."* — every raw-PII read writes an access-log row with a mandatory non-empty `reason`.

This currently **fails safe** (nobody can read raw PII at all, which is stricter than required), so it is not urgent in the security sense. But the `pii_verify` queue exists and routes tickets to humans who will eventually need to see the masked values to do their job — and the moment someone adds a `decrypt()` call to serve that need, the logging requirement must already be in place. The risk is that it gets bolted on later under pressure, without the log.

### Work

1. Reveal endpoint in `apps/tickets/views.py`, e.g. `POST /api/tickets/{public_id}/quarantine/{ref}/reveal`, with a mandatory non-empty `reason` in the body.
2. RBAC: `security` role, and/or a technician who has claimed the related `pii_verify` review item. Gate the endpoint with `@require_role(...)` from `apps/accounts/permissions.py`; `auto_reply_allowed` makes its manager-only check in `KbArticle.set_auto_reply_allowed` (`apps/kb/models.py`), which no router enforces yet.
3. Write the `PiiAccessLog` row in the **same transaction** as the decrypt — a successful read must be structurally incapable of happening without its log line.
4. Reject reads past `expires_at`.
5. Consider an audit event as well (`AuditLog.objects.record()` in `apps/audit/models.py`) for the business-level trail.

### Done when

Tests in `services/core-api/apps/tickets/tests/` cover:

- successful reveal writes exactly one `pii_access_log` row carrying actor and reason;
- empty or missing `reason` → rejected;
- wrong role → rejected;
- expired entry → rejected;
- no code path returns plaintext without a corresponding log row.

---

## 2. Calibrate the trust score: retired (ADR-0071)

The trust score, `t_auto`, `t_route` and the calibration scripts are gone
(ADR-0071, 2026-12-05). A doubt is a plain comparison that labels an
auto-routed ticket and changes no team (ADR-0066). What is left to calibrate
is `retrieval.floor` and `classification.min_confidence` (TODO 28).
The 2026-10-14 synthetic calibration run is in `evals/HISTORY.md`.

---

## 3. ~~Decide how the `other` category is gated~~ (decided 2026-09-29)

On an out-of-KB case, the classification suite now counts `insufficient_context` as correct, matching `test_refusal.py` and spec §12.2; an IT category or `auto_reply` on such a ticket still fails. `other` F1 is **0.98** under that rule. The reasoning and the alternative that was rejected (a prompt change routing non-IT tickets to `other`) are in [`evals/HISTORY.md`](../evals/HISTORY.md), entry "2026-09-29 (2)".

Left to do: the change to what the gate measures needs review by someone other than its author, like a baseline change, and the `_known_issue` note in `baseline.json` goes when the next baseline is proposed.

**Superseded 2026-10-04 by ADR-0017** for the classification suite: it now scores Jev's category choice, which names a category for every ticket, so the refusal credit no longer applies there. The refusal suite still scores `insufficient_context` as correct. This change to the gate needs the same outside review.

---

## 4. Calibrate `retrieval.floor` on Jev's scale

**Priority:** High · **Spec:** §6.3, ADR-0005, ADR-0015

### Problem

Since 2026-10-03 Jev is the reranker on every run ([ADR-0015](adr/0015-jev-reranks-the-shortlist.md), written 2026-10-04): the cross-encoder (`SHORTLIST_PROVIDER=vllm`, bge-reranker-v2-m3 on vllm-rerank) scores the fused candidates plus link-expanded chunks, and Jev re-scores its top 15. `retrieval.floor` is on **Jev's** scale and is compared only with Jev's top-1; the cross-encoder's score only orders the pool and picks the shortlist, so it no longer needs a floor of its own. Calibration is not done:

- `retrieval.floor = 0.30` (🔧) is the middle of the probe's 0.12-0.48 gap, chosen from **golden-set** data (evals/HISTORY.md 2026-10-02 (4)-(5)).
- The cross-encoder's scale still matters for which 15 chunks Jev sees: pin `RERANKER_REVISION` so an upstream commit can't move it.

Note the shape of this: it is not "the wrong number", it is "a number from a different measurement compared against this one". Fixing it by nudging `0.30` would be the worst outcome, because it would make the mismatch invisible rather than absent.

### Work

1. Pin `RERANKER_REVISION` to a commit sha in `.env.example` (it is passed to vllm-rerank).
2. Choose the Jev floor and margin on shadow pairs, not the golden set: look at Jev's top-1 distribution for tickets humans resolved from the KB vs. not.
3. Refit the trust coefficients (item 2) on Jev-scale signals before P3.

### vLLM (ADR-0009)

Every embedding comes from vLLM through ai-engine (ADR-0012); a database
embedded before that must be re-embedded through it. The vLLM path has run
on real hardware (an RTX 3060) in every full eval run since 2026-10-01, and
masking's tier-2 NER is measured on the golden set by
`evals/suites/test_masking.py`. Its quality on *real* tickets is still
unmeasured.

### Done when

`Recall@3 ≥ 0.90` holds under `vllm` + Jev with floor and margin derived from shadow pairs on Jev's scale, `RERANKER_REVISION` is a sha, and the 🔧 markers are gone from `retrieval` in `thresholds.yaml`.

> Per hard rule 9: do not move the floor to make a suite green. If the numbers disagree, that is the finding.

---

## 5. Wire up an external trace backend

**Priority:** Low · **Spec:** §11.2

### Problem

`trace_id` is minted per request and propagated core-api → Celery → ai-engine, and lands on `audit_log.trace_id`, so a ticket's history is reconstructable from the database alone. What is missing is the LangSmith/Langfuse exporter that would let you jump from a business log line into the full LLM trace (prompt, retrieved chunks, token counts) for that same request.

### Done when

A trace ID from `audit_log` resolves to a complete LLM trace in the chosen backend, with the §11.2 span attributes attached: `ticket_public_id`, `prompt_version`, `graph_version`, `thresholds_version`. (§11.2 also names `shadow_mode`; ADR-0051 dropped it, and the decision row's `rollout_snapshot` holds the flags.)

---

## 6. Follow-ups surfaced by the node-class refactor

Three defects found while converting the graph nodes to classes, each
deliberately left out of that refactor so it stays behaviour-preserving.

### 6a. ~~`AIRunRequest.prompt_version` is echoed but never honored~~ Done: `main.py` returns `settings.prompt_version`

**Priority:** Medium · **Spec:** §12.3

`main.py` returns the caller's `prompt_version` in `AIRunResponse` while the
graph runs whatever `settings.prompt_version` resolves to. The response
therefore asserts a version that did not run, which corrupts both the audit
trail and eval attribution — a metric movement gets blamed on the wrong
prompt.

Actually honoring the field is worse than the bug: it needs per-request node
construction (the graph is built once at import), and it lets a caller pick a
prompt that never passed the eval gate spec §12.3 requires. 

**Done when** `main.py` either returns `settings.prompt_version`, or rejects a
request whose `prompt_version` does not match with a 400.

### 6c. ~~The same query is embedded twice per ticket~~ Done 2026-10-04

**Priority:** Low

`HybridRetrieveNode` and `SelectFewshotsNode` both embed the identical
`subject_masked\nbody_masked` string — two HTTP round-trips where one would
do, on the latency-critical path.

**Done 2026-10-04:** `SelectFewshotsNode` reads `TriageState.query_embedding`
instead of embedding again. A caching decorator on the embedder is the **wrong** answer: the graph
is built once at import and has no request scope, so such a cache would be
process-lifetime and grow unboundedly across tickets. Related: since
ADR-0017 the category is known before few-shot selection (`classification`),
while the node still searches across all categories; whether to filter by
it is an eval question, not part of this fix.

**Done when** one embedding call per ticket is visible in a trace.

### 6d. ~~`embed()` is called while holding a DB connection~~ Done 2026-10-03

Every read now borrows a pooled connection for one statement (`db.all` /
`db.first`), so nothing can hold one across a model call. Pinned by
`test_retrieve.py::test_no_db_connection_is_held_while_embedding`.

---

## 7. Prefix every table with its owning module

**Priority:** Low · **Blocks:** nothing · **Touches:** the spec-DDL naming convention

### Problem

Browsing the database in a client (Beekeeper, pgAdmin), 20-odd tables sit in
one flat `public` list with no indication of which Django app owns them. Some
already carry a module prefix by accident of naming (`kb_*`, `review_*`,
`fewshot_examples`, `audit_log`, `ticket_embeddings`); the rest do not, so
`incidents`, `ai_runs` and `pii_quarantine` look unrelated to `tickets` even
though the `tickets` app owns all three.

The rule to adopt: **a table's name starts with its module's prefix**, e.g.
everything the authentication module (`apps.accounts`) owns starts with
`auth_`.

### Proposed mapping

Only the tables in **bold** change; the rest already conform.

| Module (app) | Prefix | Current → proposed |
|---|---|---|
| `accounts` | `auth_` | **`accounts_user` → `auth_user`** (Django's own `auth_group` / `auth_permission` then sit alongside it) |
| `tickets` | `ticket_` | `tickets` (root, unchanged) · `ticket_embeddings` · **`incidents` → `ticket_incidents`** · **`ai_runs` → `ticket_ai_runs`** · **`routing_decisions` → `ticket_routing_decisions`** · **`pii_quarantine` → `ticket_pii_quarantine`** · **`pii_access_log` → `ticket_pii_access_log`** |
| `kb` | `kb_` | `kb_articles` · `kb_chunks` · `kb_authority_log` |
| `review` | `review_` | `review_items` · `review_decisions` · **`eval_candidates` → `review_eval_candidates`** |
| `fewshot` | `fewshot_` | `fewshot_examples` |
| `audit` | `audit_` | `audit_log` |
| `itsm_mock` | `itsm_` | **`runbook_executions` → `itsm_runbook_executions`** |

Two things to decide before starting, not during:

- **PII tables:** keep them under `ticket_`, or give PII its own `pii_` module?
  They are the most security-sensitive tables in the schema, and a separate
  prefix makes them easy to spot and to target with grants.
- **Prefixes or Postgres schemas?** Schemas (`auth.user`, `ticket.ai_runs`)
  group tables natively in every client and allow per-schema `GRANT`s, but
  Django's schema support is awkward (`search_path` or quoted `db_table`).
  Prefixes are the low-risk default.

### Work

1. **Write an ADR first.** `CLAUDE.md` and `apps/tickets/models.py` state that
   table names mirror the spec DDL in `requirement.md`, and
   `infra/migrations/sql/` is written against those exact names. This change
   deliberately breaks that alignment, so it needs to be a recorded decision
   with a spec-name → table-name mapping, not a quiet rename.
2. Change `db_table` on each model and generate `AlterModelTable` migrations
   with `makemigrations`. Postgres keeps indexes, CHECKs, triggers and grants
   attached through `ALTER TABLE … RENAME` (they bind by OID), so existing
   databases migrate in place.
3. **Do not edit the historical SQL in `infra/migrations/sql/`.** On a fresh
   database those files run against the old names before the rename migration
   runs. Add a comment to each file noting the later rename instead. Make sure
   the rename migration depends on `dbextras.0002_finalize` so it runs after
   them.
4. Update the raw table names outside the ORM: `evals/calibration/*.py`,
   `evals/suites/*.py`, `apps/metrics/utils.py`, and any raw SQL in core-api
   services. ai-engine (`core/db/tables.py`) reads only `kb_articles`,
   `kb_chunks` and `fewshot_examples`, which do not change under this mapping.
   If the mapping changes, ai-engine and `0004_grants_and_audit_lockdown.sql`'s
   grant list move with it.
5. Update the table names in `docs/` (architecture, runbooks, glossary) and the
   Layout section of `CLAUDE.md`.

### Done when

- Every table in `public` except Django's own (`django_*`, `auth_group*`,
  `auth_permission`) starts with its owning module's prefix.
- `uv run pytest` passes, and so does a fresh `docker compose up` from an empty
  `db_data` volume. That proves the historical SQL still applies before the
  rename.
- `audit_log` still rejects UPDATE/DELETE and `ai_engine_ro` can still read
  exactly its three tables after the rename. Both guardrails must survive it.

---

## 8. Housekeeping

- **Golden set is synthetic.** Per spec §12.4, promote real cases into `evals/golden/tickets.jsonl` over time from the three free label sources already being captured: human overrides, technician reroutes, and reopens after auto-reply. `eval_candidates` rows are accumulating for exactly this — they just need a periodic review-and-promote pass.

- ~~**The OpenAI cost rate is a placeholder; Jev's and the draft's spend are
  not counted.**~~ Done 2026-12-23: `CLOUD_INPUT_COST_PER_1M_USD` and
  `CLOUD_OUTPUT_COST_PER_1M_USD` price `CLOUD_MODEL`, `JEV_INPUT_COST_PER_1M_USD`
  prices the tokens each Jev reply reports, and for the triage and agent runs `ai_runs.cost_usd` and
  `agent_turns.cost_usd` hold the sum.
- **The daily ceiling reads `ai_runs` only.** Agent turns, catch-up briefs and
  reply drafts record their cost but don't count toward
  `budget.daily_cost_ceiling_usd`, and nothing stops them when it is reached.
  Decide whether the chat's spend may stop triage. PII NER (billed when
  `NER_CLIENT_PROVIDER=deepseek`, the shipped value), the agent's KB searches,
  ticket drafts and category checks report no cost at all: counting them needs
  a cost field on their replies in both services.

---

## 9. Retrieval recall on the AWS demo KB

**Status (2026-10-12):** on the 500-ticket set the gate is now **recall@5** (spec §12.2), and it passes: **0.906-0.914** with the drafted answer (ADR-0021/0022), the entity graph and one page per slot; recall@3 0.872-0.876 (`evals/HISTORY.md` 2026-10-12 (5)). Open: review of the gate change (rule 9), a full run on this pipeline, the circularity caveat (the 440 drafted tickets were written by DeepSeek, which also drafts), and about 20 likely unlisted alternative pages among the misses (no relabelling). Before: **Status (2026-10-04):** the gate passes. Link expansion and Jev as the reranker ([ADR-0014](adr/0014-candidate-expansion-and-llm-reorder.md), [ADR-0015](adr/0015-jev-reranks-the-shortlist.md)) took recall@3 from 0.767 to **0.917** in every full run since 2026-10-02 (5). Five tickets are still missed: g011, g012, g048, g055, g056. The history below is from the baseline.

**Priority:** Medium (was High while the gate failed) · **Spec:** §12.2 · **ADR:** 0005

### Problem

Retrieval recall @3 is **0.767** (the 2026-10-01 baseline in [`evals/HISTORY.md`](../evals/HISTORY.md); first reached by pg_search, entry 2026-09-29 (3) in [`evals/HISTORY-archive.md`](../evals/HISTORY-archive.md)), up from 0.72 once the lexical channel started working (ADR-0013: the old BM25 matched nothing, silently). Chunk crowding was the earlier explanation; deduplicating chunks per article left recall at 0.72, so it isn't the cause.

Of the 14 remaining misses, 9 are GuardDuty and SES tickets (g048, g050–g053, g055, g056, g058, g060) where the ticket describes symptoms and the KB page uses finding or feature names. Neither BM25 nor the vector channel bridges that vocabulary gap. Some other misses are near-misses a single-page gold label rejects.

### Work

- Investigate the vocabulary-mismatch misses case by case: why a short remediation page (`guardduty.compromised-ec2`) loses to a long reference page (`guardduty_finding-types-ec2`).
- Candidate expansion through article associations, and LLM re-ordering above the floor: proposed in [ADR-0014](adr/0014-candidate-expansion-and-llm-reorder.md). Probes on multi-chunk retrieval as in production (2026-10-01 (2) in `evals/HISTORY-archive.md`): KB links 0.767 → 0.800, plus Qwen3-8B re-ordering with both-orders agreement → 0.850, nothing lost, refusal unchanged (0.850 → 0.883 with one chunk per article, since reverted). Article-first retrieval and zero-shot Laya make recall worse. Open before acceptance: a full eval run, the injection tickets, and an association source for KBs without links.
- Review whether some tickets have more than one correct page. Choose acceptable pages without looking at model output, and have someone other than the author review them, so this doesn't turn into relabelling until the gate passes (rule 9).
- Pin `RERANKER_REVISION` to a commit sha: at `main`, an upstream push moves the score scale `retrieval.floor` is compared against.
- Do not tune the tokenizer, the candidate limits or RRF k against the golden set; that is shadow-calibration work (item 2). (`retrieval.keyword_agreement_k` is gone with BM25 on the ticket, ADR-0020.)
- Re-measure, and record the run in `evals/HISTORY.md`.

### Done when

Retrieval recall meets the gate against a reviewed baseline measured on this KB.

---

## 10. ~~Ask the requester when a ticket is ambiguous (clarification branch)~~ (removed 2026-11-30, ADR-0060)

**Superseded:** the chat agent asks its own questions; the `clarify` branch, its chat flow and its queue are gone ([ADR-0060](adr/0060-triage-routes-the-agent-answers.md)). The history below is kept as written.

**Status (2026-10-12):** the requester side is built for chat tickets, [ADR-0023](adr/0023-requester-answers-the-clarifying-question.md) (accepted 2026-11-02): the question is shown, the answer masked and re-run, one round, then a person (`clarify_round_cap`); unanswered after `clarification.wait_minutes` (60 🔧) the chat offers a ticket instead of sending it to support (the owner's choice). **Left:** a live run, golden cases for the second run, and form tickets (no channel back). Earlier, 2026-10-04: the decision path is implemented, [ADR-0016](adr/0016-clarify-branch.md) (accepted 2026-11-02): `ClarificationProposal` and `classify.v6` (`v7` since), the validator's `clarify_options_in_topk`, `Branch.CLARIFY` in `router.py` (after every hard gate, never for `security`), and execution as a review item in the `clarification` queue. g151-g156 expect `clarify`. **Left:** the requester side (steps 4 and 6 below, the round cap of step 3), decided in a later ADR before shadow mode ends.

**Priority:** Medium · **Spec:** §5, §8 · **ADR:** [0016](adr/0016-clarify-branch.md)

**Proposed 2026-11-26:** [ADR-0050](adr/0050-agent-asks-branch-picks-the-path.md) would remove the `clarify` branch and let the agent ask for context instead (item 27). Nothing here moves until it is decided.

### Problem

Some tickets have a plausible KB answer but leave out the detail that says whether it applies. The 2026-10-02 (5) full run ([`evals/HISTORY.md`](../evals/HISTORY.md)) had two:

- **g148**, "I need help resetting my portal password": Jev ranks `identity-center.resetpassword-accessportal` top-1 at 0.92 and the run auto-replies 2 times in 3. The ticket never says *which* portal. The labeled g001-g005 all say "AWS access portal", "access portal" or "Identity Center".
- **g150**, "connection error when connecting to the internal server at 10.0.4.22": auto-replies 3 times in 3 with `ec2.TroubleshootingInstancesConnecting`, though nothing says the server is an EC2 instance.

The router can only guess (`auto_reply`) or hand the ticket off (`auto_route`, `hitl`, `escalate`, `block`). A human then asks the question by hand, or the requester gets an answer to a question they didn't ask.

### Work

1. **Write the ADR first.** This lets the system send the requester something other than a human reply or an approved KB answer, so it widens what the LLM can cause without a human. The ADR has to say why that is safe.
2. **The LLM proposes, the router decides.** ai-engine returns a `proposed_clarification` (the question, and which KB pages it would separate). `router.py` decides whether to ask, from deterministic rules with thresholds passed in. For example: ask only when the top page has `auto_reply_allowed` and trust falls between `t_route` and `t_auto`. Never ask on `block`, high-risk or PII-critical tickets, and never on a `RunbookProposal` (ADR-0006).
3. A new `Branch` value (e.g. `clarify`) and its `ReasonCode`s. Every limit (rounds, wait time) goes in `thresholds.yaml`.
4. **Failure paths go to HITL, each with its own `ReasonCode`:** no reply within the wait time, a reply that is still ambiguous, the round cap reached (one question, then a human), and an LLM question that is empty or malformed.
5. Wire schema in both services in the same PR (`infrastructure/dtos.py`, ai-engine `schemas.py`), new fields defaulted, `make types` for web.
6. Re-run the pipeline on the requester's reply: the original ticket plus the answer, masked again, since the reply can contain PII.
7. Golden cases for ambiguous tickets with `expected_branch: clarify`, chosen and reviewed by someone other than the author (rule 9). Don't relabel g148/g150 to make the precision gate pass.

**Cheaper first step, worth measuring before any of the above:** the auto-reply states its assumption ("If you mean the AWS access portal, …"). This is only a prompt change, so it goes through the eval gate with a version bump.

### Done when

The ADR is accepted. Ambiguous tickets reach `clarify` in the evals without lowering auto-reply precision. Every clarification failure path has a test that ends in HITL with its `ReasonCode`. And shadow mode records `clarify` decisions so they can be compared with what technicians actually asked.

---

## 11. Accept or reject ADR-0017 (Jev chooses the category)

**Status (2026-10-14):** built, [ADR-0017](adr/0017-jev-classifies-the-category.md) (accepted 2026-11-02): `ClassifyCategoryNode` asks Jev `category.v2`, `EngineSignals.classification` carries the answer, and `router.py` routes clarify and auto-route on Jev's choice, sending it to a human as `category_low_confidence` below `classification.min_confidence` (0.65 🔧). The LLM proposes no category (`propose.v8`).

**Priority:** High · **Spec:** §8, §12.2 · **ADR:** 0017

### Work

- ~~A full eval run with it built~~ Done 2026-10-04 (8): category F1 passes on Jev's choice (every category ≥ 0.93); auto-reply precision fails (0.944), see that entry's follow-ups.
- ~~A full run on the drafted tickets~~ Done 2026-10-14 (2): `category.v1` failed on them (security 0.63, guide categories); 40 reviewed relabels and `category.v2` pass every category (≥ 0.90).
- Re-measure on tickets `category.v2` was not written against (a held-out set or shadow data); it was written against the 523 classification tickets.
- Choose `classification.min_confidence` on shadow data, not the probe's 83 tickets.
- ~~Re-decide `category_consistent`~~ Removed 2026-10-04: it was true for every proposal that parsed, so its route gate never fired and its trust weight moved into the intercept.

- ~~The category gate failed on 2026-12-23 (platform 0.02, other 0.00): the multi-tag change had replaced the choice question with yes/no questions.~~ Fixed by [ADR-0080](adr/0080-one-question-chooses-the-category-yes-no-scores-add-tags.md). Accepted 2026-12-23. Left: the re-run on the fixed pipeline (2026-12-23 (2)) still fails on compute (0.83) and storage (0.82); 19 labels from the old `hardware` category were corrected on 2026-12-24 (`evals/golden/SCHEMA.md`), and the re-run of 2026-12-24 passes compute (0.90) and fails storage (0.82) and billing (0.80, 8 cases, gated for the first time); golden cases for `billing` and `storage`; tickets labelled with several tags, to calibrate `classification.min_tag_score`.
- From ADR-0080's review, open: the hourly drift sweep and the tuner's dataset still read overrides and AI tags from 2026-12-07 to 2026-12-23, made by the old classifier; a private category ranked past `classification.max_tags` is dropped before core-api sees it (no category is private today); a description-tuning run makes twice the Jev calls under a hard-coded 300 s timeout; `evals/optimize/gepa_tags.py` still takes its primary tag from the yes/no scores; `tag_refine.v2` has had no eval.

### Done when

The ADR is accepted or superseded on a full run and a held-out measurement.

## 12. Association sources for link expansion (ADR-0018)

**Status (2026-10-10):** built and measured (`evals/HISTORY.md` 2026-10-08 to 2026-10-10). Parity of the table path with the old per-ticket regex: 3,542 articles, 0 differ. Two sources remain: `authored_link` (recall@3 0.917) and `entity_graph`, the DeepSeek pointer build (0.900, pool median 21 chunks against 51). The LightRAG shared-entity graph (0.817) and embedding neighbours (0.800) were removed.

**Priority:** Medium · **Spec:** §6.3 · **ADR:** 0014, 0018

### Work

- Run `build --rescore-only` against the Dockerized Postgres once (ADR-0025). The write path ran there on 2026-11-02 (F11's `--pending` replace), after re-applying `0006_association_grant.sql`: a `db_data` volume migrated before ADR-0025 edited that file has SELECT only (`demo_kb/README.md`).
- Category F1 below 2026-10-04 on `access` and `software`, with expansion on and off: find which tickets moved.
- Choose the shipped source for the demo KB, then a full run with it on the shipped pipeline (the all-gates run of 2026-10-10 (8) used a one-chunk-per-page limit since removed).

### Done when

ADR-0018 is accepted or superseded.

## 13. Accept or reject ADR-0026 (Jev reranks with one choice question)

**Status (2026-10-13):** built and unit-tested, [ADR-0026](adr/0026-jev-reranks-with-one-choice-question.md) (accepted 2026-11-02): `RERANK_PROMPT_VERSION=rerank_choice.v1`, one choice over the shortlist plus `none`; an auto-reply must cite Jev's choice with confidence ≥ `retrieval.min_rerank_confidence` (0.9 🔧). Probe only (recall@5 0.919 → 0.929 on the same pools); no eval run, at the owner's call.

**Priority:** High, before P3 · **Spec:** §6.3, §7.1 · **ADR:** 0005, 0015, 0026

### Work

- A full eval run with `rerank_choice.v1`; explain every gate's movement.
- ~~Re-choose `retrieval.floor`~~ 2026-10-14: the floor reads Jev's passages' total, 0.6 from the golden set (ADR-0026 amendment); re-choose it on shadow pairs. Still to re-choose: `retrieval.margin`, `retrieval.min_rerank_confidence` and the trust weights; `clarification.option_margin` is back on the yes/no scale it was chosen on (ADR-0023 amendment).
- ~~Decide who judges that a ticket needs a clarifying question~~ Decided 2026-10-13: the LLM's clarify proposal, as now. On the 28 clarify tickets it proposed clarify on 25 against 19 for a Jev question ("B"), and neither asked on the 16 specific counterparts; B is not built.
- The clarify options: 2026-10-14, Jev's yes/no score per page picks the buttons (2+ buttons on 16/28 clarify tickets, 4 before). Retrieval still limits them: only 6 of 22 new clarify tickets (g615-g636) had two right readings in Jev's top 5, because the draft commits to one reading. Candidate: draft one passage per plausible reading.

### Done when

ADR-0026 is accepted or superseded on a full run, and no Jev-scale threshold is still on the noul scale.

---

## 14. Ticket lifecycle follow-ups (ADR-0028)

### Work

1. ~~Accept or reject ADR-0028.~~ Accepted 2026-10-17, with ADR-0029 (phase 2 PRE-2).
2. ~~An admin-console page for workflows (statuses, transitions, fields) and
   the ticket's moves, fields and transfer log~~ (`/settings/workflows`,
   the Board tab of `/tickets`, `/tickets/[id]`; stages folded into each status's kind by ADR-0040). Still missing: an
   approvals screen for `GET /api/lifecycle/approvals/mine`.
3. ~~Notify approvers when `require_approval` asks them~~ (done by phase 2
   F4, 2026-10-26: a mandatory in-app notice and an email, linking to the approval).
4. Run an n8n round trip and a real SMTP send once against the Dockerized
   stack, after rebuilding `core-api`, `worker` and `beat`.
   Still open: PRE-2 accepted both ADRs without it (owner's decision,
   2026-10-17). The stack has no n8n service and no SMTP relay yet.
5. ~~`OutboundHttp` checks the resolved address, then connects by name.~~ Done
   2026-12-23: it connects to the addresses it checked.
6. Sign-in (ADR-0029): ~~lock an account after repeated failed passwords~~
   (done by F13: Keycloak's brute-force detection, and the break-glass lockout),
   and show a user their sign-ins (`GET /api/auth/sessions`) with a way to end them.

### Done when

ADR-0028 is accepted, a manager can configure a workflow without the API,
and one webhook, one n8n callback and one approval have run end to end.

---

## 15. Review the multi-turn golden cases and run F3's eval gate (ADR-0034)

### Problem

`propose.v10` and `hyde_draft.v3` read a chat conversation's earlier turns
(phase 2 F3). The prompts are eval-gated like code, and F3 §g asks for at
least 20 multi-turn cases reviewed by someone other than their author
(CLAUDE.md rule 9). The 24 cases in `evals/golden/multi_turn.jsonl` were
written by Claude and are `pending`; the live gate in
`evals/suites/test_multi_turn.py` counts approved cases only, so it skips.

### Work

1. A reviewer reads each case and the page it names: does the follow-up need
   the earlier turn, does the page resolve it, is the expected branch right?
   Set `review.status` to `approved` or `rejected` and `review.reviewer`.
2. With the owner's go, run the full suites (`EVAL_FULL_RUN=1`) against the
   stack with `propose.v10` and `hyde_draft.v3`, and record the run in
   `evals/HISTORY.md`, single-turn deltas explained.

### Done when

At least 20 cases are approved, auto-reply precision is ≥ 0.95 on the
single-turn set and on the approved multi-turn cases, and the run is in
`evals/HISTORY.md`.

---

## 16. ~~Close-all in strict workflows (F7)~~ (done 2026-11-06: close-all walks the workflow's path, F7 v0.6.10 item 6)

**Priority:** Medium · **Spec:** F7 BR-F7-03, BR-F7-06 (v0.6.10 item 6)

Confirming an incident hands its tickets to nobody (agreement only), so they
stay at the pipeline status `escalated`. In a strict workflow a pipeline
status only leads to `assigned`, so close-all refuses every one of them with
`transition_not_allowed` and the incident manager has to assign and close
them by hand. Seen on the dev database. Options for the product owner: let
`automatic_move` from a pipeline status into a completed status pass for
close-all (a governance change, ADR-0028), assign linked tickets to the
incident manager at confirm, or require workflows to carry an
`escalated → resolved` transition. Also open from F7: users have no
department, so the linked-ticket list shows usernames only.


## 17. KB governance follow-ups (F6)

**Priority:** Low · **Spec:** F6 UC-F6-02 3y, UC-F6-06, v0.6.11

- **A page whose ingest failed is only audited** (`kb_ingest_failed`); the
  spec says it is "listed for `/reingest`". Done when the Pages tab marks pages
  whose chunks aren't current (`KbArticle.chunks_are_current()`) with a
  reingest button for managers.
- **The gap report's numbers are assumptions** (`kb_gaps.cluster_similarity`
  0.80, `update_similarity` 0.65, both 🔧). On the dev database's 203 refused
  tickets they give nine topics of three to six, most labelled `update` at
  0.65–0.73. Calibrate them on the shadow pilot's refusals before editors
  rely on the labels; a change is a `thresholds.yaml` pull request (ADR-0044).
- **The running dev Keycloak keeps its old realm**: `kb_editor` for `mai.bn`
  and `ha.vt` is in `infra/keycloak/smart-ticket-realm.json`, but Keycloak's
  `--import-realm` skips a realm that already exists. Recreate the keycloak
  container's data, or grant the role in its admin console.

## 18. Reporting follow-ups (F10)

**Priority:** Low · **Spec:** F10 v0.6.12

- **Confirm the reviewer report's scope** (v0.6.12 item 2): UC-F10-03's
  "team lead → 403" and AC-F10-04 disagree; the build gives every non-manager
  their own row and refuses anyone else's. The product owner decides.
- **Team at resolution**: facts carry the ticket's current team, category and
  priority. Recording them at resolution needs a column written when the
  resolution clock stops (F1).
- **Notification latency from the event**: messages don't store when their
  event happened, so K8 reads write-to-delivery. Add an event time to
  `notif_messages` if the in-app number has to include queueing.

## 19. Entity graph follow-ups (F11)

**Priority:** Medium · **Spec:** F11 v0.6.13 · **ADR:** 0037

- **Run AC-F11-03** (retrieval suite, recall@5 ≥ 0.90 with no overrides)
  when the owner says go. BR-F11-06 makes it a merge gate; the PR went up
  with it open.
- **Check the page graph and graph health against Figma** 20-1874 and
  17-1912 once the Figma connector is re-authorised.
- **One `--pending` run through DeepSeek** on the stack (`graph-builder`):
  only the write path has run live.
- ~~**A rename can move another page's pointer.**~~ Done 2026-12-23:
  `--pending` compares what each name resolves to with the last build's
  `entity_graph_resolutions.jsonl` and replaces the edges that moved.

## 20. Runbook executor follow-ups (F12)

**Priority:** Medium · **Spec:** F12 v0.6.14 · **ADR:** 0038

- ~~**Drop `runbook_executions.status`.**~~ Done 2026-12-23 (`itsm_mock.0007`).
- **Check the runbook panel and the catalog against Figma** 20-2041 and
  20-2142 once the Figma connector is re-authorised.
- **Give the dev realm an SMTP server** (a mail catcher in compose): without
  one a password-reset runbook ends `unknown`, because Keycloak answers 500.
  Only unlock and add-to-group ran live.
- **An n8n workflow for `RB-RESTART-SERVICE`.** The seed's URL is the spec's
  `n8n.congty.vn`, not on the dev allow-list; no n8n runbook has run
  against a real n8n.
- **Approve the seeded runbooks in production** (a manager, in Settings →
  Runbooks): all four ship unapproved.

## 21. People, departments and access follow-ups (F14)

**Priority:** High · **Spec:** [06-F14-org-access.md](requirements/phase-2/06-F14-org-access.md) · **ADR:** 0045 (Accepted 2026-11-05)

Done 2026-11-05: ADR-0045 accepted and merged; `PUT …/rights` replaced by
`PUT …/base-role`; department-head delegation; department reports; services
and both frontends check permissions, not role names; the CSV import's dry
run checked in the browser; the sweep run on the dev stack.

- **The Information Security Officer's sign-off** on spec §e and §i.
- **Run the first quarterly review** with `flag` (owner Q6), then switch to
  `revoke`.
- **A real HR export through the CSV import**, and the sweep's expiry
  notices on a real clock (the checks used the sample rows and found
  nothing due).
- **A department filter in the SLA report's UI**: the API takes
  `department`; the console doesn't offer it yet.


## 22. Move one-row rules onto the models (anemic models)

**Priority:** Medium · **Rules:** [where-logic-goes.md](../.claude/skills/refactor/references/where-logic-goes.md) rules 1 and 5 · checklist C-04, C-05

Some core-api models are only fields while their rules sit in `utils`
(found 2026-11-08 by grep, so the counts are rough): about 65 checks of a
row's `.state` / `.kind` outside `models.py`, and 239 inline
`.objects.filter(` calls in `utils` against 66 queryset methods. Cross-model
work and outside calls stay in services; a rule about one row's own data
becomes a model method or property, and a filter with a business name a
queryset method.

- **`sla/utils/clocks.py`** (18 checks): `clock.state in OPEN_CLOCK_STATES`,
  `in _COUNTING`, `== ClockState.PAUSED.value` become `clock.is_open`,
  `is_counting`, `is_paused`; `Clock.objects.filter(ticket=…,
  kind=RESOLUTION)` a queryset method. Start here.
- **`security/utils/alerts.py`**: `alert.state == AlertState.NEW.value` (4×),
  `alert.kind not in CREDENTIAL_KINDS` → `alert.is_new`, `is_credential`.
- **`kb/utils/drafts.py`**: `draft.state != DraftState.CONFLICT.value` and
  the like, beside the existing `KbDraft.is_editable()`.
- **`incidents/utils/incidents.py`** (7), **`itsm_mock/utils/runbooks.py`**
  (6), **`chat/utils/turns.py`** (4): the same kind of state checks.
- **One-row derivations outside the model:** `ReportFacts.department_of(ticket)`
  → `ticket.department_at_submit`; choosing the waiting review item in
  `open_review_of(ticket)` (`tickets/response_schema.py`) → a ticket method,
  the schema keeping only the shaping.
- **Inline filters with a business name** in `utils` → queryset methods. Plain
  lookups by id stay where they are.

The opposite smell (models and managers that write to other tables) is
listed in `where-logic-goes.md` under "Code that predates these rules".

### Work

One `/refactor` per file, behaviour-preserving, tests green before and after
each move; no sweep across apps in one change.

### Done when

No `.state` / `.kind` comparison of a row outside its own model in the files
above, each named filter is a queryset method, and the checklist pass on
each file is clean.

## 23. Agent (F15) follow-ups

**Priority:** High: both agent flags are on by default since ADR-0051 · **Spec:** [06-F15-agent.md](requirements/phase-2/06-F15-agent.md) · ADR-0046

- **No eval has run on any agent prompt, `agent.v4` included** (v2 adds
  rule 7: IT questions go to `ask_helpdesk` first, and rule 8: an answered
  helpdesk question gets one line, not a restated answer; v3, the F15
  amendment, adds rules 9–11: find out before asking, offer choices by ref,
  and on the chat `hand_off` a change no tool makes; v4, F17 PR 6, adds the
  cloud part: catalog first, narrow before wide, cite the query, and never
  read missing data as "no problem"), nor on
  `choose_action`'s one re-ask of an invalid reply (ADR-0046 #12, amended):
  how often DeepSeek needs it is unmeasured. The reply language now follows
  the message (FR-F15-021, amended): Vietnamese typed without accents reads
  as English. The scripted trace suite
  (`evals/suites/test_agent_traces.py`, Postgres and no model) runs
  in the offline eval gate since 2026-12-23 (`eval-gate.yml`). It still needs a
  case for the category list (ADR-0049 part 4): `list_categories`, then
  `draft_reassign` to a category added as a row. Then the live agent
  eval on `agent.v4` (OQ-F15-07, graded on actions per OQ-F15-15): write
  its harness; its cases are in `evals/golden/agent_cases.jsonl`, where
  F17 PR 9 put the cloud cases EC-F15-01..08 and 10 with their cloud-sim
  faults (they need the `infra` profile), and EC-F15-09's line is still to
  add. Add an injection-in-result case per surface. All of it before
  production picks `AGENT_CLIENT_PROVIDER`, reported ungated until a
  baseline is reviewed by someone other than its author (OQ-F15-08).
- **Rerun the injection suite** after the patterns moved to
  `graph/nodes/injection_patterns.py` (expected 1.00, triage unchanged).
- ~~**A turn has no deadline of its own in ai-engine.**~~ Done 2026-12-23:
  `limits.max_seconds` carries `AI_ENGINE_AGENT_READ_TIMEOUT_SEC`, and a turn
  past it takes no further step.
- ~~**`superseded` actions.**~~ Done 2026-12-23: `agent.sweep` ends a pending
  action whose ticket moved past its `expected_version` or whose review was decided.
- ~~**The regex tier misses a VN phone written with spaces.**~~ Done 2026-12-23,
  with passwords said in a sentence ("the password I use is …").

- ~~**`POST /api/review/items/{id}/decide` does not refuse a resolved item.**~~
  Done: `ReviewDecisions.decide` locks the item and refuses a decided one with 409 `review_already_decided`.

- ~~**`agent_step_limit` cannot fire with the shipped thresholds.**~~ Done:
  `max_steps` is 16 and only writes count against the 6-call cap.

- ~~**A `critical` ticket still reaches triage's models.**~~ Done 2026-12-23:
  ai-engine's `mask_guard` stops it like a `mask_failed` one.

- ~~**The chat's assistant page and the console's panel and draft banner are
  English only.**~~ Done 2026-12-23: both apps' phrase dictionaries cover the
  assistant's screens. They follow the header's language toggle, not
  `accounts_user.language`, and the wording needs a Vietnamese reader's check.
  Neither app's in-app guides has an assistant guide yet.

- **Ticket on click has been checked only in unit tests and the chat build**
  (2026-11-26), not yet in the browser. Hand-off tickets opened before it
  (held `awaiting_requester`) still release through the chat's own button.
  An `ask_helpdesk` question is still a chat ticket row by F3's design.

### Done when

- The trace suite passes in CI, the live agent eval is recorded in
  `evals/HISTORY.md`, and the injection suite still reads 1.00.

## 24. Agent capabilities, wave 2 (F16)

**Priority:** After item 23 is done · **Spec:** [06-F16-agent-capabilities.md](requirements/phase-2/06-F16-agent-capabilities.md) · [ADR-0047](adr/0047-agent-arguments-and-grouped-actions.md) (Proposed)

- **Built 2026-12-08:** argument guards (`lifecycle.move`, `lifecycle.fields`, `kb.drafts.create`), route-declared `target` kinds (`BR-F16-05`), turn-stable `person_N` handles (`BR-F16-04`), grouped confirmation actions (`group_seq`, `pending_actions`, conflict/limit checks, grouped confirmation cards in `admin-console` and `chat`), console `page_context`, console tools (lifecycle, KB search/drafting, diagnostic cues/runbooks, SLA breaches, teams/workload, incidents, aggregate reports), chat tools (notifications, department tickets), "Written with the assistant" (`via_agent`) labels, `agent.sweep` `pending_actions` sync, `agent.v12`, and scripted traces `AC-F16-01..08` in `evals/suites/test_agent_traces.py`.
- **Left:** accept or reject ADR-0047 after reviewing the build, browser checks on both UIs, and run the live agent eval on `agent.v12` alongside item 23.
- **Note on entry condition:** F15's live agent eval from item 23 is still pending.

### Done when

- F16 is merged, AC-F16-01..08 pass in the trace suite (done), browser checks are recorded, and the live agent eval on `agent.v12` is recorded in `evals/HISTORY.md`.

## 25. Infrastructure for the agent (F17)

**Priority:** Owner's choice, ahead of item 23 (F17 §a.1) · **Spec:** [06-F17-infra.md](requirements/phase-2/06-F17-infra.md) · [ADR-0048](adr/0048-agent-reaches-infrastructure.md) (Accepted)

- **Spec and ADR-0048 accepted 2026-11-24**, every open question decided
  (§k, §o.13). Merged: PR 1, `cloud-sim` and the `infra` compose profile
  (`services/cloud-sim/`, `infra/observability/`); PR 2 (#39), core-api's
  `apps/infra` with the cloud and Alertmanager clients, `InfraScope`, the
  four `infra:` permissions, the resource and alert reads, masked free text
  and the `infra_queries` record; PR 3 (#42), the catalog and structured
  metric, log and trace queries (`domain/queries.py`) with links to
  Prometheus and Kibana; PR 3a (#44), customers (`infra_customers`, the
  reporter's customer on each ticket, F1's tier floor `sla.tier_floor`).
- **Open, stacked, for the owner to merge in order:** F15's amendment
  (#50); PR 4 (#51), raw PromQL through `parse_query` and
  `prom-label-proxy` (`domain/promql.py`); PR 3b (#52), ticket cues
  (`services/cues.py`, the `ticket_cues` flag, the `infra` queue and
  `worker-infra`); PR 5 (#49), changes (`services/changes.py`: confirm and
  draft routes, `outcome_unknown`, the ticket comment); PR 6 (#54), the
  agent's cloud tools, the retry rule by tier, `max_read_calls`, step
  counting by `X-Agent-Step` (only a write opens free reads in its step,
  capped by `agent.max_free_reads_per_step`; a step above the surface's
  cap is refused), the injection screen reading a cloud name's separators
  and case breaks as spaces, and `agent.v4`; PR 7 (#53), the console's
  Cloud pages, query receipts and warnings; PR 8 (#55), the chat's cloud
  cards, receipts in the turn's language and picks (`infra_resource_picks`,
  each on the turn its press sent; a ticket takes those after the previous
  hand-off turn); PR 9, AC-F17-01..09 and F15's cloud cases as scripted
  traces, their `agent_cases.jsonl` lines, and these docs.
- **Left:** TODO 23's live eval of `agent.v4` and of the cloud cases, never
  run; a run of the `infra` profile end to end, which would also check the
  Elasticsearch field names (`labels.openstack_project_id`, `log.level`, …,
  from the APM Server's usual OpenTelemetry mapping); no browser check is
  recorded for the Cloud pages or the chat's cards. The owner's items from
  ADR-0051 stay in TODO 28 (the daily gate notices, release rule RL-02).
- **Built ahead of F15's evals by the owner's choice.** F17 adds write tools
  to an agent whose prompt has never run against a model, and ADR-0051 turns
  both agent flags on by default before item 23 is done.
- **Elasticsearch scope rests on core-api alone** (no paid licence for
  document-level security): raw DSL stays out, and the builder's project
  filter is pinned by mutation-checked tests (and AC-F17-02's trace).

### Done when

- F17's nine PRs are merged and AC-F17-01..09 pass in the trace suite.

## 26. Ticket categories as data, parts 2–4 (ADR-0049)

**Priority:** Medium · **Spec:** ADR-0049

Part 1 (the `ticket_categories` table, its foreign keys, the read and rename routes, the console pickers) is built. Part 2 (the category set on the wire) is built and waits on its eval run. Part 3 (a workflow per category) is built and confirmed. Part 4 (the agent reads the categories) is built. The owner answered the last open questions on 2026-11-28.

### Work

1. ~~**Part 2, the category set on the wire.**~~ Built 2026-11-26, but **the eval run is still owed**: `test_classification` and `test_end_to_end` on `category.v3`, to show no movement against `category.v2` (the options reach Jev in slug order now, not v2's order). What was built: `AIRunRequest.categories` (slug, description) in core-api `dtos.py` and ai-engine `schemas.py` in one PR; ai-engine builds Jev's question from them and `category.v3.json`; category fields become `str`; `Router.route` takes the snapshot and records `categories_used`; `is_security` replaces the `security` slug in the router, `check_category_scope` and the SLA clocks' P2 priority. New reason codes `category_set_invalid`, `category_not_routable`. Needs an eval run that shows no movement against `category.v2`. With it or after it, a manager may edit a category's description and `is_routable` with a reason (open questions 1 and 2): the PATCH accepts them from managers only, and the audit row keeps the old and new text.
2. ~~**Part 3, a workflow per category.**~~ Superseded 2026-11-29 by [ADR-0058](adr/0058-a-workflow-s-triggers-choose-it.md): the category's workflow is gone, and a trigger on the category carries it (item 29). Built 2026-11-26 as open question 3 proposes: a nullable `workflow` on the category, set on the Categories page with a reason (`categories:manage`); at an automatic route and at a review handoff a ticket at a handoff status moves into it (none means the default workflow; a handoff with no category leaves it where it is) at the same status, carrying same-named field values, and a ticket that can't move is audited `category_workflow_skipped`. A reviewer's correction decides the workflow; a reopen or a reassign doesn't move the ticket, which the owner confirmed on 2026-11-28 (open question 3).
3. ~~**Part 4, the agent.**~~ Built 2026-11-26: `GET /api/categories` at `AgentTier.READ` (06-F15 §h.3), a console `list_categories` tool, and the console tools take any slug instead of the six. Employees keep no `categories:read`: the chat surface has no category tool (confirmed 2026-11-28). The agent's trace suite has never run (item 23), so no eval covers the new tool; a trace case is owed there: `list_categories`, then `draft_reassign` to a category added as a row.
4. ~~**Settle ADR-0049's open questions.**~~ Answered 2026-11-28. A manager may make an unmeasured category routable; the Categories page warns that its routing accuracy is measured only by the next full eval run, and `evals/report.py` lists a routable category with no golden cases as unmeasured. Still owed: golden cases for any category made routable without them, so the next full run gates it.
5. ~~**Before anything can deactivate a category** (no route does in part 1), fix what an inactive category breaks:~~ Done 2026-12-23, all four; the refusal is `no_active_category`.
   - `SlaConfig.draft` / `edit` and `KbDrafts.update` refuse a policy's or draft's own category even when it isn't changing, so a policy can't be replaced and a draft's title and body can't be saved. Check only a changed category, as `TeamConfig.set_categories` does.
   - `Assignment.category_for` refuses a team that owns no active category with `category_required` and an empty list, which the reassign dialog can't act on. Give it its own refusal.
   - `TeamForm` builds its "(inactive)" options from the form's draft, so an unticked one disappears until a reload. Build them from the saved team.
   - Publishing a draft copies its category without checking that it is still active.

6. ~~**Before a category is made private** (none is), decide whether a private *secondary* tag hides a ticket (ADR-0068).~~ Done 2026-12-23: it does, for every reader (ADR-0068 decision 5).

### Done when

A category added as a row (with a description that passed review and an owning team) is offered to Jev, routed only once marked routable, and covered by per-category F1.

## 27. Decide and build ADR-0050 (the agent asks; the branch picks the workflow path)

**Priority:** Medium · **Spec:** §8 · **ADR:** [0050](adr/0050-agent-asks-branch-picks-the-path.md) (Proposed)

### Work

1. Run the agent's trace suite (`evals/suites/test_agent_traces.py`) and `agent.v3` against a real model, and settle the bar the agent must clear (open question 1).
2. Write the propose version without shape (e) and run the eval: auto-reply precision must stay at or above its floor.
3. Answer open questions 2–5: how an n8n action is marked as changing a system, the agent's ask cap, `ticket_clarifications`, and workflow conditions on built-in fields.
4. Then build it: remove `clarify` in both services in one PR, pass `proposed_missing_information` to the agent, add `ticket.branch`, `ticket.reasonCode` and `ticket.priority` to the action fields, and enforce the rule for flows that change systems.

### Done when

The chat shows three outcomes, the agent asks for missing context and asks the helpdesk again, no `clarify` decision is recorded, auto-reply precision holds its floor, and an n8n flow that changes a system can't start from an automatic branch.

## 28. Live by default: revisit before a production database exists (ADR-0051)

**Priority:** High before any production database · **ADR:** [0051](adr/0051-a-flag-alone-makes-a-branch-live.md) (Accepted)

### Work

1. **A guard outside the database.** `SHADOW_MODE` is gone, so nothing
   holds a branch back without writing the flags table, and a database
   copied between environments keeps its flags. The owner chose no guard for
   the R&D stage (first round, answer 4).
2. **The daily gate notices.** `rollout.sweep` tells managers once a day
   about a live branch whose computed gate isn't met. With every flag on,
   nothing is held back, so the shadow-agreement gates (reroute rate,
   clarify agreement) have no data and read as not met: managers get a
   notice for `auto_route` and `requester_questions` every day, and for
   `auto_reply` while fewer than three low-risk pages are approved. Decide
   whether a gate with no data is reported.
3. **Calibration pairs** (item 2): a live auto-route or auto-reply reaches
   no reviewer, so its ticket gets no verdict.

### Done when

The owner has decided each of the three, and the decisions are recorded in
an ADR that amends or supersedes 0051.

## 29. Workflow triggers: what ADR-0058 leaves (ADR-0058)

**Priority:** Low · **ADR:** [0058](adr/0058-a-workflow-s-triggers-choose-it.md) (Proposed; replaces ADR-0055's rules, the owner chose the design 2026-11-29)

### Work

1. Mark ADR-0058 Accepted once the owner has looked at the build, and ADR-0055 Accepted for the decisions it keeps.
2. Open a workflow's diagram in the browser: add, edit, turn off and delete a trigger, and see a tie refused with its tickets. Only unit tests and a console build have run.
3. Route a ticket through the full stack with a trigger on, at both handoffs, and check the transfer's audit row (`selected_by`, branch, priority).
4. If ADR-0050 removes `clarify`, a trigger on that branch never matches again: refuse new ones and list the old ones for a workflow admin.
5. ~~The way-out check runs only when a trigger is added or turned on.~~ Done 2026-12-23: a triggered workflow also refuses a change that closes a handoff status's last way out (`workflow_has_no_way_out`).

### Done when

A trigger has chosen a real ticket's workflow at both handoffs, the canvas has been used in a browser, and a trigger can't be left pointing at a branch that no longer reaches a handoff.

## 30. The drafted hand-off ticket: what ADR-0059 leaves (ADR-0059)

**Priority:** Medium · **ADR:** [0059](adr/0059-the-agent-drafts-the-ticket-its-person-sends.md) (Proposed; the owner chose the design 2026-11-29)

### Work

1. Mark ADR-0059 Accepted once the owner has looked at the build.
2. Open the chat's ticket card and the console's "conversation that led here" in a browser; only unit tests, the trace suite and the two builds have run.
3. Run the agent eval (TODO 23) on agent.v11 and agent_write.v11, including a hand-off case that checks the draft keeps placeholders and copies nothing from a tool result.
4. Merge with `f15/agent-trace`: both add `agent.0011` migrations (a merge migration is needed) and both change `choose.py`, `turns.py` and the agent wire schemas.

### Done when

A real hand-off has opened a drafted ticket the person changed, staff have read its conversation on the ticket, and the agent eval has run on v11.

## 31. Four branches: what ADR-0060 leaves (ADR-0060)

**Priority:** High · **ADR:** [0060](adr/0060-triage-routes-the-agent-answers.md) (Accepted 2026-11-30)

### Work

1. Run the eval gate on `propose.v12` (the LLM now proposes only `no_runbook`, `runbook` or `insufficient_context`, ADR-0071) and record it in `evals/HISTORY.md`.
2. Relabel the golden set's `auto_reply` and `clarify` cases (about 600) to what the four-branch router should do with them, reviewed by someone other than the author (rule 9); until then `test_end_to_end` leaves them out and counts them.
3. Watch confirmed hand-offs (`agent_needs_staff`, `agent_unresolved`) that now auto-route: they act live under ADR-0051 with the floor and category bar still hand-chosen (TODO 28).
4. Remove the review form's last auto-reply fields from core-api (`ReviewAction.EDIT_AND_SEND`, `kb_verdict` on `DecideIn`) and decide what the KB gap report reads in place of `kb_verdict = wrong`.
5. Retire the phase-2 requirement text that still describes auto-reply and clarify (F3, F6, F9, F10, F15) when those specs are next revised.

### Done when

`propose.v12` has a full eval run on record, the golden set has no case expecting a removed branch, and a confirmed hand-off has been routed on the live stack.

## 32. Scenario workflows: what ADR-0061 leaves (ADR-0061)

**Priority:** Low · **ADR:** [0061](adr/0061-scenario-workflows-and-blocked-escalated-handoff.md) (Accepted 2026-11-30)

### Work

1. Route a blocked, an escalated, a P1 and a reviewed ticket through the live stack and check each lands in its workflow at the same status key; release the blocked one and check it stays in Security.
2. Open the four workflows in Admin › Settings › Workflows: the seeded statuses have no coordinates, so check the canvas lays them out.
3. Decide whether a released blocked ticket should move to its category's workflow at the review hand-off instead of staying in Security.

### Done when

Each scenario has been routed on the live stack and the canvas shows the four workflows.

## 33. ~~F18 automation through n8n: build it (ADR-0062)~~ *(Superseded by ADR-0063 / item 34)*

**Priority:** Closed · **ADR:** [0062](adr/0062-n8n-is-the-automation-engine.md) (Superseded 2026-12-01 by [0063](adr/0063-an-event-bus-and-auto-transitions.md)) · **Spec:** [F18](requirements/phase-2/06-F18-automation.md)

The event catalog and webhook payload v1 from item 1 remain; `apps/automation`, `infra/n8n/`, the `automation` compose profile, and `/admin/settings/automation` were retired in F19, and business-time idle timers moved into `apps/lifecycle`. Re-saving the same free text with PII no longer fires `ticket.field_changed` (2026-12-23, `pii_quarantine.value_hash`).

## 34. F19 event bus and event-driven workflow rules (ADR-0063)

**Priority:** Medium · **ADR:** [0063](adr/0063-an-event-bus-and-auto-transitions.md) (Accepted 2026-12-01) · **Spec:** [F19](requirements/phase-2/06-F19-event-bus-and-auto-transitions.md)

### Work

1. ~~Answer F19 §k (OQ-F19-01..10).~~ Done 2026-12-01 (retired external n8n; unified n8n-style `WorkflowEventRule` with no artificial workflow gates or loop caps).
2. ~~Build in F19 §n's order, retiring `apps/automation` and `infra/n8n/`.~~ Built 2026-12-01 (`apps/events`, unified `WorkflowEventRule`, repeating `IdleTimer`, `AddComment`/`SetPriority`/`CallWebhook` headers, 3-tab workflow editor with `Entry rule` copy).

### Done when

AC-F19-01..07 pass, and both an in-place rule (3-day reminder comment) and a status-moving rule (reply resuming work) are exercised end to end on the live stack.

## 35. Service status page & "Me Too" incident linking

**Priority:** Medium · **Builds on:** F7 (mass incidents), F17 (infrastructure health)

### Problem

Requesters currently see an incident banner only after opening a ticket that matches an incident. There is no proactive status page in `services/chat` showing active cloud service health or confirmed mass incidents, so affected users still submit duplicate tickets through triage instead of linking straight to an ongoing incident.

### Work

1. Expose a scoped status read endpoint in `core-api` combining confirmed F7 mass incidents (with latest broadcast and ETA), scheduled maintenance windows, and F17 component health summaries (never leaking raw internal alerts or other customers' projects).
2. Add a **"Me Too" / "I'm affected"** endpoint that creates a linked incident ticket through `ticket_intake` (masked inline, linked under the incident advisory lock, immediately receiving the latest broadcast without flooding triage).
3. Add a System Status view in `services/chat` (and maintenance-window management in `admin-console` if included).

### Done when

A requester can view live service status and confirmed incidents in `services/chat`, click "I'm affected" to link directly to an active incident, and receive subsequent broadcasts and close-all resolution without duplicate triage runs.

## 36. Proactive alert-to-investigation loop (F17 + F19 AIOps)

**Priority:** Medium · **Builds on:** F7, F17 (`apps/infra`), F19 (`apps/events`)

### Problem

The F17 cloud tools and `Cues` enrichment only run reactively after a person opens a chat or ticket. Firing Alertmanager alerts in `cloud-sim` / production observability do not automatically trigger pre-investigation or incident correlation.

### Work

1. **Write an ADR first** covering the system-initiated read-only investigation boundary (no signed-in user session, strict read-only tool subset, ADR-0006 HITL preserved for all runbooks and cloud mutations).
2. Add a verified Alertmanager webhook intake route in `core-api` that emits a domain event on `apps/events` (`infra.alert_fired` / `infra.alert_resolved`).
3. Wire an F19 subscriber/task that correlates firing alerts with open F7 incidents (or proposes a new incident / diagnostic ticket), runs deterministic `Cues` enrichment, and triggers a bounded **read-only** agent investigation attaching a masked root-cause brief and proposed runbook for staff review.
4. Put alert-dedup windows, severity filters, and step caps in `thresholds.yaml`; any investigation failure degrades cleanly to a standard ticket/incident with its own `ReasonCode`.

### Done when

A firing Alertmanager alert from `cloud-sim` emits an F19 domain event, correlates or opens a proposed incident with `Cues` and a read-only masked diagnostic summary, and never executes a write or runbook without human approval.

## 37. Safe multimodal attachments (screenshots & log files with PII redaction)

**Priority:** Medium · **Builds on:** inline two-tier PII masking, F5 (`PiiReveal`), `ticket_intake`

### Problem

Cloud support tickets frequently depend on error screenshots, `.log` files, stack traces, or config snippets, but tickets and comments currently accept plain text only. Passing raw uploads to an LLM would violate the masking and quarantine boundary.

### Work

1. **Write an ADR first** covering object storage (e.g., MinIO in `docker-compose.yml`), MIME/size limits (`thresholds.yaml`), retention/TTL, and how raw attachments are quarantined vs. redacted.
2. Add an attachment upload pipeline in `core-api` with MIME/magic-byte and size validation, extracting text from log/config files and screenshots (OCR or VLM behind `ai-engine`, ADR-0012).
3. Pass all extracted text through the two-tier PII/secret masking engine before storage or LLM exposure; a masking failure or detected credential triggers the existing `mask_failed` / `critical` PII path and F8 security alert, and raw unredacted files remain gated behind F5-style audited access.
4. Add upload, preview, and masked-transcript UI in `services/chat` and `services/admin-console`.

### Done when

A requester can attach a screenshot or `.log` file to a chat/ticket, extracted text is masked before reaching `ai-engine`, a leaked secret inside an upload triggers a security alert and blocks LLM exposure, and unit tests cover every failure path degrading to HITL.

## 38. Real-time streaming via SSE (replacing 1.5s polling)

**Priority:** Medium · **Builds on:** Redis (already in stack), F19 (`apps/events`), F15 agent trace

### Problem

Agent step traces currently poll every 1.5 s, and ticket threads, notifications, and the Kanban board rely on manual refresh or polling, adding unnecessary latency and API load.

### Work

1. Add a Redis pub/sub bridge fed from committed F19 `apps/events` notifications and live `agent_steps` updates.
2. Expose authenticated SSE endpoints in `core-api` (respecting `SessionAuth`, `Access.of(user)` scoping, and session revocation on sign-out/access changes) for active agent turns, ticket threads, notifications, and board/queue updates.
3. Update `services/chat` and `services/admin-console` to consume SSE streams with automatic reconnect and graceful fallback to polling on disconnect.

### Done when

Agent steps, new comments, notification bell badges, and board status moves appear live in both frontends over SSE without 1.5 s polling, and revoking a user's session immediately terminates their open stream.

## 39. ~~Rejected and escalated reviews leave a ticket with no owner~~ (done 2026-12-03, ADR-0064)

**Priority:** Medium · **Builds on:** ADR-0061, the three-stage ticket page

### Problem

A review decided with `reject` or `escalate` is not in `review_decisions._HANDOFF`, so the ticket gets no team and no person. The ticket page offers neither on an ordinary review; security reviews, runbook reviews and assistant drafts still can.

### Done when

Every review decision leaves the ticket with a team, or with a stated reason it has none, and a test covers each.

## 40. Finish ADR-0066 (straight to the AI's category)

**Priority:** High · **Builds on:** [ADR-0066](adr/0066-route-straight-to-the-ais-category.md)

### Done when

1. Golden cases that expect `hitl` for a doubt are relabelled by a reviewer other than the author, and a full eval run is recorded.
2. `route_waiting_reviews --dry-run` has been read by the owner, and the command run on the dev database.
3. The ticket page's "Wrong team?" button and its "The AI was unsure" notice have been checked in a browser.

## 41. Check the one Work screen on the running stack

**Priority:** Medium · **Builds on:** ADR-0065, TODO 14

### Done when

The Summary, List and Board tabs, a move made from a row, a card dragged without a form, a sent move form, and the two workload pages (as a manager, a lead and a member) have been checked against the running stack.

## 42. Finish ADR-0067 (a department is a team)

- Accept the ADR, or change it, after the owner reads it.
- Run the merge on the real dev database: `manage.py plan_department_merge` first, then `migrate`.
- Check the Departments and Teams pages in a browser.
- ADR-0068 (who reads which tickets): accept or change it.
- HR and other sections on the helpdesk are set aside (2026-12-04): the focus is cloud vendor tickets.

## 43. Help Box: what ADR-0069 leaves (ADR-0069)

**Priority:** Medium · **Builds on:** [ADR-0069](adr/0069-help-box-filing-and-report-time-cues.md), F17 §o

### Problem

The Help Box and its report-time cues are unit-tested against cloud-sim in-process only. The access, quota, security, firewall and port cues are built; cue reads stop after `INFRA_CUE_READ_TIMEOUT_SEC`; keyed secrets in JSON and env lines and PEM private keys are masked. What the enrichment spec names that the simulator has no source for is not read: IP reputation, WAF and DDoS events, the cost of a change, a 30-day usage peak, snapshots, replication lag, routes, floating IPs and load balancers.

### Done when

- The Help Box has been tried on the Docker stack (`infra` profile) in the browser, and the Cues panel shows the report run, with the access, quota and security cues on the filings that call for them.
- Each source above either has a cue, read from a backend that has it, or is dropped from the spec by the owner.

## 44. Every offered ticket drafted: what ADR-0073 leaves (ADR-0073)

**Priority:** Medium · **ADR:** [0073](adr/0073-every-offered-ticket-is-drafted.md) (Proposed; the owner chose the design 2026-12-05)

### Work

1. Mark ADR-0073 Accepted once the owner has looked at the build.
2. Open the chat on a failure hand-off and a no-page reply in a browser: the card should show "Drafting your ticket…", then the draft; only unit tests and the chat's type check have run (`next lint` is not configured in the chat).
3. Add `ticket_draft.v1` cases to the agent eval (TODO 23): a draft keeps placeholders, is in the person's language, and holds nothing a tool returned.

### Done when

A failure hand-off has opened a ticket drafted on request, and an eval covers `ticket_draft.v1`.


## 45. F20 Solved before: similar resolved tickets after handoff

**Priority:** Medium · **ADR:** [0076](adr/0076-solved-tickets-are-shown-after-handoff-never-used-before-it.md) (Accepted 2026-12-10) · **Spec:** [F20](requirements/phase-2/06-F20-solved-before.md)

### Work

1. ~~Answer F20 §k and write ADR-0076.~~ Done 2026-12-10.
2. ~~Build in F20 §n's order: the query and route, the panel, "This helped", the console tool.~~ Built 2026-12-11 on `f20/solved-before`; unit tests, the tool projections and the AC-F20-07 trace pass.
3. Check the tab in a browser on a ticket with, and one without, an embedding.
4. After two weeks of presses, set `solved_before.min_similarity` from pressed vs unpressed similarity (OQ-F20-04).

### Done when

AC-F20-01..08 pass and the panel has been checked in a browser on a ticket with, and one without, an embedding.

## 46. F21 Catch-up brief: what is left after the build

**Priority:** Medium · **ADR:** [0077](adr/0077-a-catch-up-brief-is-written-on-request-and-cites-every-line.md) (Accepted 2026-12-11) · **Spec:** [F21](requirements/phase-2/06-F21-catch-up-brief.md)

### Work

1. ~~Answer F21 §k, write ADR-0077, build in F21 §n's order.~~ Built 2026-12-11 on `main`; unit tests pass.
2. Rebuild core-api and ai-engine (`migrate` runs at start; copy the `BRIEF_*` lines from `.env.example` into `.env`), then check the card in a browser: a reassigned ticket (highlighted), a press, a ref that scrolls to its message, Accurate / Wrong, a second press with nothing new (no model call), and ai-engine stopped (`brief_engine_unavailable`).
3. Run `evals/suites/test_ticket_brief.py` once against a live ai-engine, record it in `evals/HISTORY.md`, and decide which of its numbers join the gate (hard rule 9 applies from then on). Grow `evals/golden/brief_threads.jsonl` beyond four threads, with reviewed per-line support labels.
4. After two weeks of presses, read Accurate / Wrong against `dropped_line_count` and `withheld_count`, and revisit `brief.long_thread_items` (🔧).
5. Cue re-checks publish no domain event, so the brief cannot read them; add one if resolvers ask for it.

### Done when

AC-F21-01..09 pass, the card has been checked in a browser, and the eval suite has run once with its numbers recorded.

## 47. F22 Reply drafting: what is left after the build

**Priority:** Medium · **ADR:** [0078](adr/0078-a-reply-draft-is-written-on-request-and-a-person-sends-it.md) (Accepted 2026-12-11) · **Spec:** [F22](requirements/phase-2/06-F22-reply-drafting.md)

### Work

1. ~~Answer F22 §k, write ADR-0078, build in F22 §n's order.~~ Built 2026-12-11 on `main`; unit tests pass.
2. Rebuild core-api, ai-engine and the console (`migrate` runs at start; copy the `REPLY_DRAFT_*` lines from `.env.example` into `.env`), then check in a browser: Draft on the reply box with each source ticked, a source that reads nothing (a ticket with no embedding for Similar), Draft on the ResolvePanel message, the overwrite prompt after an edit, sending a draft (the row gets `sent_comment` and `edit_distance`), and ai-engine stopped (`reply_draft_unavailable`).
3. Run `evals/suites/test_reply_draft.py` once against a live ai-engine, record it in `evals/HISTORY.md`, and decide which of its numbers join the gate (hard rule 9 applies from then on). Grow `evals/golden/reply_threads.jsonl` beyond four threads.
4. A report of edit distance, then reopens and low ratings of resolutions whose reply came from a draft (F22 §k, still open); revisit `reply_draft.max_per_person_per_hour` and `link_window_minutes` (🔧).
5. A reply held for a mask check links to no draft, even once released; link on release if the numbers need it.
6. ~~The move route's `reply_draft_id` link has no route-level test.~~ Done 2026-12-23.

### Done when

AC-F22-01..07 pass, the draft has been checked in a browser, and the eval suite has run once with its numbers recorded.

## 48. F23 Runbook plans: what is left after the build

**Priority:** Low · **ADR:** [0079](adr/0079-a-runbook-runs-only-when-a-plan-s-context-holds-on-verified-beliefs.md) (Accepted 2026-12-18) · **Spec:** [F23](requirements/phase-2/06-F23-runbook-plans.md)

### Work

1. ~~Answer F23 §k, write ADR-0079, build in F23 §n's order.~~ Built 2026-12-18 on `claude/belief-edge-system-arch-1c98c0`; unit tests pass.
2. ~~Accept ADR-0079.~~ Accepted 2026-12-18 at the owner's request to finish this item before merge.
3. ~~Browser check.~~ Done 2026-12-18 on a separate compose project with cloud-sim: Runbooks › Plans listed v1 in draft, Approve was refused with the evaluations kept, a loop run from the page drafted v2, Approve, Turn live (disabled until the shadow ends) and the predicate builder worked. It found that the page asked for reasons with `window.prompt` (now a dialog).
4. ~~Live check on cloud-sim.~~ Done 2026-12-18: a shadow intention sent nothing; a live one sent one `start` (audited `system` with the plan's name), the system re-check read `cleared` and the intention succeeded with two internal comments; with the server's host down nothing was selected; with the customer's domain suspended the start was refused (`runbook_send_failed`, a comment, a `plan.needs_person` notice). It found three bugs, all fixed: `RB-START-SERVER`'s seed failed the catalog's own check, the loop never pruned weak predicates (so the seeded v1, whose fault predicate changes no case, could never be approved), and a failure on an unassigned ticket notified nobody. The 14-day shadow was stood in for by moving `shadow_started_at` back.
5. History. ~~The last simulated day is never marked `is_simulated`.~~ Fixed (`shift_sim_time --days 0`, called after the last day). The live check built its history from 48 real tickets through the cue path instead of running `tools/simulate`; a simulated-weeks run has not been made with F23 in place.
6. ~~Run `plan_draft.v1` through an eval.~~ First run 2026-12-18 (`evals/HISTORY.md`): 8/8 on lint, improvement and exact fix, 3 runs of 3. Its follow-ups (noisy and inexpressible scenarios, a run on real history) are open.
7. ~~A predicate builder.~~ Done: New version edits the context as rows from `/api/plans/catalog`.
8. Approve `RB-START-SERVER` in the catalog on the dev database (Admin → Runbooks) and run the loop there once resolved tickets with handoff cues exist; until then no plan can be approved there.
9. ~~Close the seven gaps the 2026-12-22 check found, with the safety suite (eval plan stage 1).~~ Done 2026-12-22 (ADR-0079's amendment, `apps/plans/tests/test_safety.py`). Four drafter scenarios (pd01, pd03, pd06, pd08) tested rules code now fixes and were replaced; `plan_draft.v1` scored 8/8 on the new set and the changed goal text (2026-12-22, `evals/HISTORY.md`). Decide whether `plans.min_true_fires` should rise from 5: five clean fires still allow a 45% error rate, 60 about 5%.
10. ~~Eval plan stages 2–6.~~ Run 2026-12-22 (`evals/HISTORY.md`), on synthetic desks and the simulator. Left: someone other than their author reviews `evals/golden/plan_draft_cases_hard.jsonl`, and scenarios `plan_draft.v2` was not written against.
11. ~~The owner reviews ADR-0079's second amendment, first of all the reporter's tick (BR-F23-15).~~ Rejected 2026-12-24: the tick is gone (ADR-0083).
12. Real evidence: 25 tickets fixed by staff running `RB-START-SERVER` before a draft is offered (`plans.min_runs_to_draft`), then a passed final test and 14 shadow days with 20 matching picks. History starts empty: older starts were not runbook runs.
13. Inconsistent staff block approval: with 1% stray starts about 4 of 43 synthetic desks could approve a plan, with 5% about 1 of 54. Keep `plans.min_precision` at 1.0 or say how stray starts get corrected in history.
14. Coverage reads each belief alone: a new combination of familiar values is still acted on.
15. ~~A plan that keeps failing, a test short of tickets, no news when watching ends, edits tried blind.~~ Done 2026-12-23 (ADR-0079's 2026-12-23 amendment). The owner reviews it, and `plans.max_failures_in_a_row` (3).
16. A stray start by staff can't be marked as one, so it keeps counting against every later plan (point 13). Letting a manager leave a ticket out of the history needs a second person's approval, or it is a way round the floors: the owner decides.
17. ~~A plan starts servers someone turned off on purpose.~~ Fixed 2026-12-23 for stops the ticket's changes cue shows (BR-F23-20). Since 2026-12-25 the `server.power` cue sees one for `plans.stop_lookback_days` (30).
18. ~~A plan with no usable past tickets is tested, fails for good, and drafts come out empty.~~ Fixed 2026-12-23 (BR-F23-21): the console shows how many tickets are missing and offers the test once they are there.
19. Let "Test and improve" use the facts ADR-0081 added. They are `by_hand` in `beliefs.py` because showing them changes what the drafter reads: run its eval first.
20. ~~The review of ADR-0081's branch: a failed on-demand check read as no problem, a person's condition lost to a draft, a queued suggestion run after its time.~~ Fixed 2026-12-24.
21. ADR-0082 (one "Test and improve" run, a person chooses its suggestion) is built and Proposed: the owner accepts it. It has not been run against a live drafter in the browser.

22. ~~Build ADR-0083 in F23 §n's order.~~ Built 2026-12-24..25, unit-tested. Left: check a staff run and a first draft in the browser; measure `plans.min_runs_to_draft` and `plans.stop_lookback_days`, both assumptions. `POST /api/plans` still lets a person write a version 1 by hand; the console never calls it.

### Done when

~~ADR-0079 is accepted, a plan has gone draft → shadow → live on the simulator with a checked goal, and the drafter's eval has run once.~~ Done 2026-12-18. Items 5 (a simulated-weeks run), 6's follow-ups and 8 remain, none blocking.
