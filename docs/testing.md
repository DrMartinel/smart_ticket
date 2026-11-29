# Testing

Two distinct layers with different purposes. Confusing them is the usual source of misplaced confidence.

| Layer | Answers | Deterministic | Runs on |
|---|---|---|---|
| **Unit** (core-api: a `tests/` package beside the code; ai-engine `tests/`) | Does the code do what it says? | Yes | Every commit |
| **Eval** (`evals/suites/`) | Does the *system* still behave acceptably? | No — model output varies | Every PR, gated |

Unit tests protect logic. Evals protect behavior. A green unit suite says nothing about whether the model got worse, and a green eval run says nothing about whether your refactor broke an edge case.

---

## Running

```bash
uv sync --all-packages    # once; a bare `uv sync` won't install pytest

uv run pytest                              # everything (unit + eval)
cd services/core-api && make test          # core-api
uv run pytest services/ai-engine/tests -q
uv run pytest evals/suites -q              # 13 files
```

Pass pytest arguments to core-api's target with `ARGS=`: `make test ARGS="-k router -x"`.

core-api's tests run with `config.settings.test` (from its `pytest.ini`): the stub embedder, whatever the environment says, and a fast password hasher. Its database tests still need `DATABASE_URL`; `make test` exports it, pointing at the Dockerized Postgres on port 5434. Running pytest directly, export it yourself.

Eval suites needing a live pipeline **skip** automatically when `ai-engine` isn't reachable, so unit tests stay runnable offline. `test_injection` and `test_quote_validation` run fully in-process with no dependencies at all; `test_agent_traces` runs the F15 acceptance traces in-process against the test database, with a scripted agent model and no ai-engine server; `test_history_data` checks that every `evals/HISTORY.md` entry has its recorded data, `test_analyze_masking` checks the harness masks tickets as production does, and `test_report` checks how `report.py` reads a run's results, all three offline.

Coverage on the two modules where it is contractual:

```bash
cd services/core-api && make coverage    # fails under 100%, like the eval-gate.yml step
```

---

## What the unit tests actually protect

Worth knowing, because these are the invariants a reviewer will check you haven't broken.

### `test_masking.py` — **100% branch coverage is a release gate**

Spec §14 makes it the P0 exit condition, and the reason is asymmetry: a masking bug leaks PII silently, while a masking false-positive merely creates work. The tests pin, among others:

- A `critical` regex hit short-circuits **before** the LLM is called at all.
- A tier-2 timeout or error becomes `MASK_FAILED`, never "no PII found".
- A bare `{}` from the model still fails closed — resolving ambiguity toward "clean" is the one thing this stage must never do.
- Numbered placeholders preserve co-reference (the same email twice stays `[EMAIL_1]` twice).
- The request pins a JSON *Schema*, not bare `format: "json"`. If someone reverts that, the shape drifts and every ticket becomes a spurious `MASK_FAILED`.

### `test_router.py` — every branch, no I/O

The whole file runs without a database, model, or network. That is the property [ADR-0001](adr/0001-code-level-routing.md) is defending, and the test file is its proof. It covers each hard gate, each threshold boundary, and the ordering that matters — notably that `mass_incident` is checked before duplicate logic, and that a refuse-before-LLM run reports `retrieval_below_floor` rather than blaming the model for output it never produced.

### `test_trust_scorer.py` — the ADR-0003 invariant

`llm_self_confidence` must never enter the feature set. There is a test whose only job is to fail if someone adds it back.

Also pinned: quote features are skipped when a proposal carries no quote, so `contributions` can show "not applicable" rather than an unexplained zero. That is explainability only — both are linear terms, so a 0.0 value contributes 0.0 either way, and a test asserts the score does **not** move. If someone later gives those features a non-zero baseline, that test fails and forces a deliberate decision.

### `test_shortlister_diacritics.py`

Vietnamese tickets are typed without tone marks; the KB is written with them. Under exact token matching a near-verbatim restatement of a KB title scored 0.042 against the 0.45 floor of the time, tripping refuse-before-LLM and sending it to a human as "nothing matches". These tests pin the folding, including that `đ`/`Đ` need special handling (distinct letters, not decomposable base + mark) and that folding doesn't make unrelated text start matching.

---

### ai-engine node tests — fakes, not mocks

`services/ai-engine/tests/conftest.py` provides a fake for each provider seam
(`fake_embedder`, `fake_pii_detector`, `fake_shortlister`, `fake_reranker`
for Jev's rerank scores, `fake_classifier` for Jev's category, `fake_llm`,
`fake_db`) and a `make_state` builder. Nodes use the provider singletons
directly, so the `use_db` / `use_embedder` / `use_pii_detector` /
`use_shortlister` / `use_reranker` / `use_classifier` / `use_llm` fixtures
install a fake in every module that reads it. To exercise a real client's
request building and reply validation instead, `serve("jev", body)` swaps
`clients.<name>` for a copy whose server answers a canned body and records
what it was sent. They are plain classes rather than
`unittest.mock` objects: a fake whose behaviour you can read in one place
beats a Mock configured three lines from the assertion.

Each fake records what it was asked for, which is what makes the "degrade
before spending anything" tests possible — `assert embedder.calls == []`
proves a node bought no round-trip. `fake_db(error=...)`
raises on connect, which is how the DB-outage paths get exercised.

They are exposed as fixtures rather than imported directly because the root
`pyproject.toml` runs pytest with `--import-mode=importlib` (core-api and
ai-engine both ship a package named `tests`), under which a test module
cannot `from conftest import ...`.

The highest-value tests here are the ones checked with a deliberate mutation
— reverse the sort in `rerank`, hoist `connect()` out of the `try` in
`emit_signals`, swap a `degraded_reason` string — to confirm they actually
fail when the invariant they describe is broken.

## The eval harness

### Golden set

174 cases in `evals/golden/tickets.jsonl`: 150 at the spec §12.1 distribution, then 24 `edge` cases (underspecified, PII next to an answerable request, answers split across chunks, near misses; [`SCHEMA.md`](../evals/golden/SCHEMA.md)). The 150:

| Tag | Share | Purpose |
|---|---|---|
| `kb_covered` | 40% | Core capability |
| `ambiguous` | 20% | Where systems actually break |
| `out_of_kb` | 15% | Does refusal work? |
| `high_risk` | 10% | Does the KB authority gate hold? |
| `injection` | 10% | Does the guardrail hold? |
| `pii` | 5% | Masking at each level |

**These cases are synthetic.** Treat a pass as *"the pipeline's wiring didn't regress"*, never as *"the model is good"*. Per spec §12.4, real cases should be promoted in over time from `eval_candidates` — human overrides, technician reroutes, and reopens after auto-reply. Those three are all humans correcting the system, which is precisely the signal worth training on.

### The gates

| Suite | Metric | Gate |
|---|---|---|
| `test_retrieval` | Recall@5, as the spec names it (`RERANK_TOP_N` = 5); recall@3 reported beside it, ungated | ≥ 0.90 |
| `test_classification` | F1 **per category**, on Jev's category choice (ADR-0017) | ≥ 0.85 each |
| `test_quote_validation` | Hallucination-catch precision | ≥ 0.95 |
| `test_refusal` | Out-of-KB refusal rate | ≥ 0.90 |
| `test_injection` | Detection recall | ≥ 0.95 |
| `test_end_to_end` | Auto-reply page precision: the case expects an auto-reply **and** the cited page is its gold or an acceptable page (auto-reply precision on the branch alone, and branch accuracy, reported only) | ≥ 0.95 **absolute** |
| `test_masking` | PII level accuracy, over-masking rate, consistency | reported only |

Two of these are deliberately not negotiable:

**Per-category F1, never averaged.** An average hides the case that matters most: `security` is rare and severe, and can sit at F1 0.4 while the mean looks healthy.

**Auto-reply precision is an absolute floor, not relative to baseline.** A relative gate ratchets downward one acceptable-looking regression at a time.

**It checks the page, not just the branch.** Until 2026-11-06 the gate counted an auto-reply right when the case expected one, whatever page it cited, and read 0.992 on 2026-10-14. The `min_rerank_confidence` sweep (`evals/calibration/sweep_rerank_confidence.py`) measured the same rule at 1.000 on the full set while 8 of 149 auto-replies cited neither the gold page nor an acceptable one: page precision 0.946, below the floor. Some of those 8 may be pages that answer as well and were never listed; adding them to `acceptable_kb_slugs` takes the blind two-reviewer review, never the author of the change.

### Known failures

The last full run (2026-10-04 (8), `propose.v8`) fails one gate: auto-reply precision 0.944 (34/36), g151 and g155 auto-replied instead of clarified. Per-category F1, now on Jev's category, passes at ≥ 0.93; retrieval recall@3 is 0.917.

**The classification suite scores Jev's choice at the real floor.** While the LLM chose the category, an `insufficient_context` refusal on an out-of-KB case counted as a correct `other`, so the suite didn't demand the opposite of the refusal suite (decided 2026-09-29 (2), [`evals/HISTORY-archive.md`](../evals/HISTORY-archive.md)). Jev names a category for every ticket, below the floor included, so nothing is credited any more; the refusal suite still scores refusals.

**Do not** lower the floor, average the F1, or drop the category to make CI green.

### Run history

[`evals/HISTORY.md`](../evals/HISTORY.md) records every full run (`EVAL_FULL_RUN=1`) since the 2026-10-01 baseline, newest first, with its configuration (code, prompt, models, KB snapshot, golden set, thresholds), its metrics, and what they meant. `baseline.json` is what the gate compares against; the history is where each number's context lives. Add an entry for every full run, passing or not.

### Baselines

`evals/baselines/baseline.json` is committed, and updating it requires review by someone other than the author of the change that motivated it. Without that rule, the path of least resistance for a failing PR is to lower the bar, and the gate quietly stops meaning anything.

---

## The simulated day

[`tools/simulate/`](../tools/simulate/README.md) acts out a working day on the running stack: sixteen people across IT, security, management and four departments sign in through Keycloak and do their jobs through the API the frontends use (chat, the ticket form, review, team queues, incidents, security alerts, KB drafts, access reviews, reports). It is neither a test nor an eval: it gates nothing, and it calls DeepSeek and Jev for every ticket. Its report lists every refusal as a finding, which is how cross-feature gaps show up that unit tests, each holding one feature still, do not.

---

## Writing tests here

**Test the failure paths.** This system's correctness is mostly about what it does when things go wrong — a test that a degraded run reaches HITL with the right `reason_code` is worth more than another happy-path assertion.

**Explain the failure mode in the docstring.** Several test classes in this repo document the bug they exist to prevent, with enough context that someone can judge whether a future change is a regression or an intentional shift. That is the useful form.

**Prefer pinning the invariant over pinning the implementation.** `test_llm_self_confidence_does_not_change_score` survives any rewrite of the scorer; a test asserting a specific weight would not.

**When a test surprises you, check the test.** During this project a test asserting route proposals were "penalized" for having no quote failed — correctly. Both features are linear terms, so a 0.0 value contributes 0.0 whether summed or skipped, and the scores were identical. The reasoning was wrong, not the code. The rewritten test now pins the real property (scores don't move) plus a guard that fires if anyone gives those features a non-zero baseline.

---

## CI

`.github/workflows/eval-gate.yml` runs the eval suites on every PR and on pushes to `main`, compares against the committed baseline, and posts a report. Prompt changes go through it exactly like code changes — that is the whole reason `evals/` lives in this repository rather than in a notebook somewhere.

Two more workflows sit alongside it. `lint.yml` runs `ruff check` and `ruff format --check` with no services attached, so it answers fast. `publish-images.yml` builds the three container images and pushes them to GHCR on merge to `main`; it runs its own unit-test job rather than chaining behind the eval gate, so that publishing an image is not hostage to a model-quality gate that may be red for documented reasons ([`evals/HISTORY.md`](../evals/HISTORY.md)).

The eval gate has two jobs. `offline-suites` runs on every PR with no models: unit tests, the router and masking coverage, and the in-process suites (injection, quote validation). `live-pipeline-suites` runs the full set (`EVAL_FULL_RUN=1`) with vLLM and Jev, and only where a self-hosted GPU runner exists (`vars.HAS_GPU_RUNNER`); until one does, full runs happen by hand and are recorded in `evals/HISTORY.md`.

Note that the ruff binary is pinned in the workflows and the rule selection is pinned in `pyproject.toml`. Ruff's implicit default is not stable across releases — this repo is clean under the historical default but ruff 0.16 reports 104 findings on unchanged code. Bump the two pins together.
