# CLAUDE.md

Guidance for Claude Code working in this repository.

## What this is

Smart Ticket Triage — AI-assisted cloud support: a chat agent that answers from the
KB and the cloud, and ticket classification and routing, with human-in-the-loop
guardrails at every step.
Implements [`requirement.md`](requirement.md) (Architecture Specification v2, in
Vietnamese). Section references in code and docs (`§5`, `§8`, `§10.3`) point back
to it; it is the source of truth for *intent*.

## The organizing principle — read this before changing anything

> **The LLM produces proposals. Deterministic code makes decisions.**

Nearly every structural choice in this repo follows from wanting that boundary to
hold while prompts, models, and retrieval all change underneath it. Three
mechanisms enforce it at three levels:

| Level | Mechanism |
|---|---|
| Types | Every LLM-authored field is prefixed `proposed_` |
| Code | `router.py` is the only place a `Branch` is chosen, by a pure `Router` built from the thresholds |
| Database | `ai-engine` connects as a role that can only `SELECT`, except that the offline entity-graph build replaces its own `kb_article_associations` rows (ADR-0025) and closes the rebuild requests it answers (ADR-0037) |

Things that look needlessly indirect — the `proposed_` prefixes, KB answer
authority living on KB rows instead of in model output, a pure router built
from thresholds passed in — exist to stop the LLM from quietly acquiring
authority it was never granted. **Check the ADRs and
[`load-bearing.md`](.claude/skills/refactor/references/load-bearing.md) before
simplifying:** they record what breaks without it. Code comments don't (see
*Comments and docstrings*).

## Hard rules (violating these is a regression, not a style choice)

1. **`router.py` stays pure.** `Router` is a frozen object built from the
   thresholds (no default); `Router(th).route(...)` does no I/O and imports no
   global config. Need data for a decision? Fetch it *before* the call
   and pass it. This is what makes every branch testable with no DB, model, or
   network — and what lets decisions be replayed against
   `routing_decisions.thresholds_used`.
2. **No magic numbers.** Every tunable lives in
   [`thresholds.yaml`](services/core-api/config/thresholds.yaml) — not a
   constant, not a default argument. Timeouts, connect budgets and other
   operational settings go in the root `.env.example` (below), never as a
   default in settings code or docker-compose.yml.
3. **Degrade toward humans.** Every new failure path reaches a person (HITL, a
   team, or security's hold, ADR-0066) with a specific `ReasonCode` (add it to the enum — the dashboard is built on the
   enum, free text is invisible to it). Never toward "assume it's fine."
   `mask_failed` resolving toward "no PII found" is the single worst regression
   possible here.
4. **No shared contracts package (ADR-0010).** Each schema is defined in the
   module that uses it (the ADR has the table). The ai-engine wire shapes exist
   in both services — core-api `infrastructure/dtos.py`; in ai-engine,
   `schemas.py` for the HTTP bodies and the graph's own `graph/ticket.py`,
   `graph/nodes/infer/proposals.py`, `graph/nodes/emit_signals/signals.py`
   and the agent's `graph/agent_state.py` for what they carry — so change **both in the same PR**; until the cross-service
   integration tests exist, nothing else catches drift. Never define routing or
   routing types (`Branch`, `ReasonCode`, …) in ai-engine, and
   never put a type `router.py` needs in a Django `models.py`. After a core-api
   schema change, regenerate TS types; never hand-edit
   `lib/types/generated.ts` in `services/admin-console` or `services/chat`. New fields on persisted schemas need
   a **default** so old rows still deserialize.
5. **`proposed_` prefixes are load-bearing.** Don't strip them "for consistency."
   The asymmetry between `proposal.proposed_intent` and `decision.branch` is the point.
6. **The LLM's self-confidence never enters routing** (ADR-0003, ADR-0071): no
   router input carries it.
   A test exists whose only job is to fail if someone adds it back.
7. **A runbook runs by itself only through a live plan whose context holds on
   verified beliefs** (ADR-0079, superseding ADR-0072's "never by itself"). A
   `RunbookProposal` is still advice a person runs. A plan (`apps/plans`) is
   selected by pure code over the handoff cues' stored evidence, never over a
   `proposed_*` field, a category or a description; it must be approved by
   core-api's own replay, watched in shadow and turned live by a person, and
   its goal is checked after (`compare == cleared`), else a person is told
   under a `runbook_*` `ReasonCode`. No other path runs a runbook on the AI's word.
8. **Retrieval thresholds compare against the reranker's score (Jev's,
   ADR-0015), never the cross-encoder's or the RRF fusion score** (ADR-0005).
   RRF is rank-derived; its magnitude means nothing. The cross-encoder only
   orders the pool and picks Jev's shortlist.
   Any PR touching `graph/nodes/retrieve/` / `graph/nodes/candidate_pool/` / `graph/nodes/rerank/` needs this check —
   the bug it prevents does not fail loudly.
9. **Never lower an eval floor to make CI green.** Not the per-category F1 floor,
   not the retrieval or refusal floors, and don't average per-category F1 or drop
   a category. A gate retires only with the branch it measured, by ADR
   (ADR-0060 retired the auto-reply precision floor). Baseline updates require review by someone other than the author.

## Commands

```bash
uv sync --all-packages            # NOT plain `uv sync` — see Gotchas
cd services/admin-console && npm install
cd services/chat && npm install
```

core-api's commands are targets in [`services/core-api/Makefile`](services/core-api/Makefile);
run `make` there to list them. Its recipes are the canonical spelling. It does
not export `DJANGO_SETTINGS_MODULE` (that would override `pytest.ini`'s test settings).

**Settings come only from the root `.env`** (git-ignored) and real
environment variables, which win; an empty value counts as unset. Neither the
settings code nor `docker-compose.yml` holds a default, and nothing reads the
root `.env.example`: it is the template (`cp .env.example .env`, needed for
pytest too), documenting every setting, its shipped value and why. Its values
point at the Dockerized Postgres/Redis on host ports; compose passes each
container an **allowlist** of its own settings from `.env` and sets the
container wiring itself. A new setting goes in the settings code (type only),
`.env.example` (value and why), **and** that service's `environment:` in
`docker-compose.yml`; tests fail if any of the three disagree. A value
changed in `.env.example` doesn't reach an existing `.env`: diff after
pulling. ai-engine's DSN is `AI_ENGINE_DATABASE_URL`, never `DATABASE_URL`
(core-api's read-write role, ADR-0004), and its container never receives the
latter. `thresholds.yaml` is separate and stays where it is.
Extra arguments go in `ARGS=`, e.g. `make test ARGS="-k router -x"`.

```bash
cd services/core-api
make test           # unit tests (DB tests use the Dockerized Postgres)
make coverage       # masking + router at 100%, the contractual gate
make typecheck      # mypy + django-stubs; config in root pyproject.toml, version pinned by uv.lock
make lint           # ruff check + format --check, pinned to match lint.yml
make check          # lint + typecheck + test
make runserver      # :8000; also: worker, beat, shell
make makemigrations / make migrate
make load-demo-kb ARGS="--approver manager1"   # demo KB, see demo_kb/README.md;
                    # then ai-engine's build --rescore-only writes the entity-graph edges
make types          # regenerate web TS types after any contract change
```

Whole workspace, from the repo root:

```bash
uv run pytest                              # everything (unit + eval)
uv run pytest services/ai-engine/tests -q
uv run pytest evals/suites -q              # 13 files; live ones skip if ai-engine is down
uv run mypy                                # all four packages
```

Full stack (7 containers + the `vllm` profile for models). Migrations run automatically on `core-api` start:

```bash
cp .env.example .env && docker compose up -d --build
```

The console and the chat with `next dev` on the mounted source, so an edit needs no rebuild
(`docs/development.md`):

```bash
docker compose -p infra -f docker-compose.yml -f docker-compose.dev.yml up -d --build --no-deps admin-console chat
```

ai-engine against the Dockerized stack:

```bash
uv run --project services/ai-engine uvicorn ai_engine.main:app --app-dir services/ai-engine/src --port 8001 --reload
```

CI (`.github/workflows/`) spells its commands out instead of calling the
Makefile, so keep the two in step when you change one.

Ports: web 3000, core-api 8000, ai-engine 8001, **Postgres 5434**, **Redis 6380**
(host-published to avoid collisions; internally still `db:5432` / `redis:6379`).

## Layout

| Concern | Path |
|---|---|
| The routing decision (a pure `Router`, the only place a `Branch` is chosen) | [router.py](services/core-api/apps/tickets/domain/router.py) |
| PII masking (inline, two-tier; 100% branch coverage is a release gate) | [masking.py](services/core-api/apps/tickets/domain/masking.py) |
| What happens to a ticket after submit (embed → incident check → ai-engine → score → route → act) | [pipeline.py](services/core-api/apps/tickets/services/pipeline.py) |
| `AIEngineClient`, core-api's only route to ai-engine and, through it, to every model (ADR-0012; transport only, never judgement) | [infrastructure/](services/core-api/infrastructure/) |
| PII regex patterns | [patterns.py](services/core-api/apps/tickets/domain/patterns.py) |
| Every tunable number | [thresholds.yaml](services/core-api/config/thresholds.yaml) |
| Operational settings and their defaults (URLs, models, timeouts, top-k), for both services and compose | [.env.example](.env.example) |
| The Docker stack | [docker-compose.yml](docker-compose.yml) (repo root; DB image and raw SQL in [infra/](infra/)) |
| ai-engine wire schema (`AIRunRequest`/`AIRunResponse`, proposals, signals, embed/NER bodies) | core-api [dtos.py](services/core-api/infrastructure/dtos.py) · ai-engine [schemas.py](services/ai-engine/src/ai_engine/schemas.py) (HTTP bodies), [ticket.py](services/ai-engine/src/ai_engine/graph/ticket.py), [proposals.py](services/ai-engine/src/ai_engine/graph/nodes/infer/proposals.py), [signals.py](services/ai-engine/src/ai_engine/graph/nodes/emit_signals/signals.py), [agent_state.py](services/ai-engine/src/ai_engine/graph/agent_state.py) |
| The AI pipeline (LangGraph) | [graph/triage.py](services/ai-engine/src/ai_engine/graph/triage.py) |
| Prompts and Jev's questions (versioned `.md` / `.json`, eval-gated like code) | [core/prompts/](services/ai-engine/src/ai_engine/core/prompts/) |
| Reviewer-facing explanation | [TrustSignalsPanel.tsx](services/admin-console/components/TrustSignalsPanel.tsx) |
| Raw SQL (grants, CHECKs, HNSW, triggers) | [infra/migrations/sql/](infra/migrations/sql/) |
| Golden set + baselines + calibration scripts | [evals/](evals/) |
| KB source snapshot (AWS docs; fetcher, sources, manifest) | [demo_kb/](demo_kb/) |
| Ticket lifecycle after triage: workflows, transitions, rules, actions (ADR-0028); each workflow's entry rules (`WorkflowTrigger`), which choose a ticket's workflow at handoff (ADR-0058); event-driven rules and idle timers (F19, ADR-0063) | [apps/lifecycle/](services/core-api/apps/lifecycle/), the engine in [engine.py](services/core-api/apps/lifecycle/services/engine.py), the triggers in [triggers.py](services/core-api/apps/lifecycle/services/triggers.py), event rules in [event_rules.py](services/core-api/apps/lifecycle/services/event_rules.py), idle timers in [idle.py](services/core-api/apps/lifecycle/services/idle.py) |
| Domain event bus: durable `domain_events` log, in-transaction and after-commit subscribers (F19, ADR-0063) | [apps/events/](services/core-api/apps/events/), the bus in [bus.py](services/core-api/apps/events/services/bus.py), registrations in [subscribers.py](services/core-api/apps/events/subscribers.py) |
| Ticket categories: the set, the read and rename routes (ADR-0049) | [apps/categories/](services/core-api/apps/categories/), the service in [categories.py](services/core-api/apps/categories/services/categories.py) |
| SLA clocks, calendars and policies (F1, ADR-0030); business time in [business_time.py](services/core-api/apps/sla/domain/business_time.py) | [apps/sla/](services/core-api/apps/sla/), the clocks in [clocks.py](services/core-api/apps/sla/services/clocks.py) |
| Teams, assignment at handoff, take and reassign (F2, ADR-0031); a team is a department, `acc_departments` (ADR-0067) | [apps/teams/](services/core-api/apps/teams/), the service in [assignment.py](services/core-api/apps/teams/services/assignment.py) |
| Chat conversations and the earlier masked turns a question carries (F3, ADR-0034) | [conversations.py](services/core-api/apps/chat/services/conversations.py) |
| The agent's knowledge-base search: the query masked, the helpdesk's retrieval run in ai-engine, authorized pages only, no ticket (ADR-0053) | [search.py](services/core-api/apps/kb/services/search.py); ai-engine [graph/search.py](services/ai-engine/src/ai_engine/graph/search.py) |
| A requester's tickets: list, thread, reply, reopen, rating, the stale-wait sweep (F3) | [apps/requester/](services/core-api/apps/requester/), the service in [tickets.py](services/core-api/apps/requester/services/tickets.py); comments in [comments.py](services/core-api/apps/tickets/services/comments.py) |
| Rollout flags, gates and threshold change requests (F9, ADR-0035) | [apps/rollout/](services/core-api/apps/rollout/), the live check in [rollout.py](services/core-api/apps/rollout/services/rollout.py) |
| Mass incidents: matching, the detector, confirm, broadcasts, close-all (F7) | [apps/incidents/](services/core-api/apps/incidents/), the service in [incidents.py](services/core-api/apps/incidents/services/incidents.py) |
| Security alerts: raising, grouping, ack targets, triage and release (F8) | [apps/security/](services/core-api/apps/security/), the service in [alerts.py](services/core-api/apps/security/services/alerts.py) |
| KB drafts, review, authority queue and gap report (F6, ADR-0036) | [apps/kb/services/](services/core-api/apps/kb/services/): [drafts.py](services/core-api/apps/kb/services/drafts.py), [authority.py](services/core-api/apps/kb/services/authority.py), [gaps.py](services/core-api/apps/kb/services/gaps.py) |
| Reports: the nightly facts table, every report and its scope, CSV, the weekly email (F10) | [apps/reports/](services/core-api/apps/reports/), the queries in [reports.py](services/core-api/apps/reports/services/reports.py), the facts in [facts.py](services/core-api/apps/reports/services/facts.py), the runbooks page's figures in [runbooks.py](services/core-api/apps/reports/services/runbooks.py) |
| The entity graph as a KB feature: a page's edges, editor overrides, rebuild requests, graph health (F11, ADR-0037) | [graph.py](services/core-api/apps/kb/services/graph.py); the `--pending` build in ai-engine [build.py](services/ai-engine/src/ai_engine/core/associations/build.py), run by compose's `graph-builder` |
| Notifications: the event catalog, `Notifier.emit`, sending (ADR-0033) | [apps/notifications/](services/core-api/apps/notifications/), the catalog in [vocabulary.py](services/core-api/apps/notifications/domain/vocabulary.py) |
| People, departments and access: URN permissions, roles, scoped grants, reviews (F14, ADR-0045) | system data in [data.py](services/core-api/apps/accounts/domain/data.py), helpers in [catalog.py](services/core-api/apps/accounts/domain/catalog.py), the evaluator in [access.py](services/core-api/apps/accounts/domain/access.py), grants in [grants.py](services/core-api/apps/accounts/services/grants.py); `roles.py`, `departments.py`, `people.py`, `reviews.py`, `org_import.py` beside it in `services/` |
| What happens to an agent turn: masking, queueing, the run task, the sweep, hand-off, ending (F15, ADR-0046) | [apps/agent/](services/core-api/apps/agent/), the service in [turns.py](services/core-api/apps/agent/services/turns.py); the reasons and their texts in [vocabulary.py](services/core-api/apps/agent/domain/vocabulary.py) |
| Opening a ticket: masking, storing, quarantine entries, queueing the pipeline (also for the agent) | [intake.py](services/core-api/apps/tickets/services/intake.py) (`ticket_intake`), never `Ticket.objects.create` with raw text |
| Runbook plans (BDI): verified beliefs, the context grammar and lint, pure selection, intentions, the goal check, the replay that gates approval, the offline loop (F23, ADR-0079) | [apps/plans/](services/core-api/apps/plans/): the domain in [domain/](services/core-api/apps/plans/domain/) (`selection.py`, `predicates.py`, `replay.py`), intentions in [intentions.py](services/core-api/apps/plans/services/intentions.py), approval in [plans.py](services/core-api/apps/plans/services/plans.py), the loop in [loop.py](services/core-api/apps/plans/services/loop.py); ai-engine's drafter [plan_draft.py](services/ai-engine/src/ai_engine/plan_draft.py) |
| Runbooks: the catalog, execution, Keycloak and n8n executors (F12, ADR-0038) | [apps/itsm_mock/](services/core-api/apps/itsm_mock/), the service in [runbooks.py](services/core-api/apps/itsm_mock/services/runbooks.py), the executors in [executors.py](services/core-api/apps/itsm_mock/clients/executors.py) |
| A simulated OpenStack with metrics, logs, traces and faults (F17, ADR-0048; dev and test only), and the `infra` compose profile around it | [services/cloud-sim/](services/cloud-sim/) ([README](services/cloud-sim/README.md)); Prometheus, Alertmanager and APM config in [infra/observability/](infra/observability/) |
| The cloud as one caller sees it: scope, resource reads, metric, log and trace queries, raw PromQL, query receipts (F17, ADR-0048) | [apps/infra/](services/core-api/apps/infra/): scope in [scope.py](services/core-api/apps/infra/services/scope.py), queries in [observability.py](services/core-api/apps/infra/services/observability.py) (built in [queries.py](services/core-api/apps/infra/domain/queries.py), raw PromQL in [promql.py](services/core-api/apps/infra/domain/promql.py)), receipts and warnings in [recording.py](services/core-api/apps/infra/services/recording.py) |
| Cloud changes: confirm and draft routes, `outcome_unknown`, the ticket comment (F17) | [changes.py](services/core-api/apps/infra/services/changes.py) (`InfraChanges`) |
| Ticket cues: what support sees read about a ticket's resources, and the chat's picks (F17 §o) | [cues.py](services/core-api/apps/infra/services/cues.py) (`Cues`, `Enrichment`, `Cues.pick`), templates in [domain/cues.py](services/core-api/apps/infra/domain/cues.py); run on the `infra` queue by compose's `worker-infra` |
| The agent's cloud tools and what they show the model (F17) | ai-engine [tools/infra.py](services/ai-engine/src/ai_engine/agent/tools/infra.py), the projections and injection screen in [projection.py](services/ai-engine/src/ai_engine/agent/tools/projection.py) |
| The console's Cloud pages and the chat's cloud cards (F17) | admin-console [app/infra/](services/admin-console/app/infra/) and [components/infra/](services/admin-console/components/infra/); chat [CloudCards.tsx](services/chat/components/CloudCards.tsx) |

Services: `core-api` (Django + Ninja) owns **every decision and every write
but one** (the `entity_graph` association rows, written by ai-engine's
offline build, which also closes the rebuild requests it answers, ADR-0025,
ADR-0037) · `ai-engine` (FastAPI + LangGraph) has **no
authority**: while triaging it returns signals and a proposal only and writes
nothing, and its agent graph (F15, ADR-0046) acts only by calling core-api
routes as the person, never by writing the database. It is the **only vLLM client** (ADR-0012: core-api's embeddings
and PII NER go through its `/v1/embed` and `/v1/pii/detect`) · `web` (Next.js) is a thin client with no business logic.

**If you are adding a feature that decides something, it belongs in core-api.**

### Where logic goes

Logic lives with the data it describes: rules about one row go on the model,
which rows count goes on the queryset, and work across several models goes
in a service class. Endpoints and schemas stay thin. The layer table, the five
rules (extract by meaning, a `_helper` is the last resort, a class has to earn
it, model methods stay pure-ish), the code that predates them and what
`apps/core` may import are in
[`where-logic-goes.md`](.claude/skills/refactor/references/where-logic-goes.md):
read it before adding a module, class or helper in core-api.

## Where to make a change

| To change… | Go to |
|---|---|
| Which KB pages the agent may answer from | A page's authority (granted by a manager, pinned to its text's SHA-256, `KbArticle.is_authorized()`) and `retrieval.min_rerank_confidence` (ADR-0053) — **not** the prompt. Triage never answers a ticket (ADR-0060) |
| A KB page's text | A draft (`kb_drafts`) a second person approves (F6, ADR-0036); never a direct write to a page's title or body (only `load_demo_kb` imports the snapshot) |
| How a branch is chosen | `router.py` (and add branch tests) |
| What a degraded ticket run records, or a new `degraded_reason` from ai-engine | `apps/tickets/services/pipeline.py` — not `tasks.py`, which is only the entry point |
| What the model is asked | `ai-engine/core/prompts/*.md` — bump the version in filename and `PROMPT_VERSION` in `.env.example` (and your `.env`) |
| What Jev is asked | `ai-engine/core/prompts/*.json` — bump the version in filename and `RERANK_PROMPT_VERSION`, `CATEGORY_QUESTION_VERSION` or `CATEGORY_TAG_QUESTION_VERSION` the same way |
| What counts as PII | `patterns.py` (regex) or the NER prompt `ai-engine/core/prompts/pii_ner.v*.md` |
| What is in the demo KB | `demo_kb/sources.json` (then `fetch.py`), approvals and risk tiers in `demo_kb/curation.json` — never by editing fetched pages |
| The entity-graph edges link expansion follows | ai-engine `core/associations/build.py`, which writes them; after `load-demo-kb`, its `--rescore-only` (`demo_kb/README.md`). An edit marks them stale and `graph-builder`'s `--pending` rebuilds them; an editor's correction is a `kb_association_overrides` row (`KbGraph`), never an edit of an edge |
| How relevance is judged | ai-engine `graph/nodes/retrieve/`, `graph/nodes/candidate_pool/` (shortlister), `graph/nodes/rerank/` (Jev) |
| How the category is chosen | ai-engine `graph/nodes/classify_category/` and its question's instructions `core/prompts/category.v*.json`; the options are the active `ticket_categories` rows' descriptions (ADR-0049); the confidence bar in `thresholds.yaml` |
| Any tunable number | `thresholds.yaml`, nowhere else, by pull request; give a changed file a new `version` (ADR-0044) |
| Which area a console page sits in | Daily work in the Workspace (`components/AppShell.tsx`); figures, authority, rollout, thresholds and settings in Admin under `/admin/*` (`lib/areas.ts`, ADR-0039). Old paths redirect in `next.config.mjs` |
| Whether a branch acts live | Admin → Rollout (F9 flags; every flag starts on, ADR-0051); never a code path around `Rollout.is_live`, and "held back" only through `RoutingDecision.was_held_back()` / `objects.held_back()` |
| Sign-in, token lifetimes | `apps/accounts/services/sessions.py` (sessions), `SessionAuth` in `apps/accounts/permissions.py`, `AUTH_*` in `.env.example` (ADR-0029); the frontends' `lib/session.ts`, never `localStorage` |
| Who may call what | A route's `require(Permission.…)`; a new permission is a `Permission` URN with its metadata in `apps/accounts/domain/data.py`, never a check on a role name (ADR-0045). A new route goes in `ADDED_SINCE_SNAPSHOT` in `test_access_equivalence.py`. Every route also declares `agent=AgentTier.…` (ADR-0046): `NONE` unless the F15 tier table (06-F15 §h.3) names it. Frontends read `user.permissions` through `can()` in `lib/permissions.ts`. Which tickets a person reads: `Access.ticket_filter` / `covers_ticket` (the handling department, private categories, ADR-0068), never a filter of its own |
| Someone's access | Admin → People & access: a grant (`grants.grant`), a custom role (`roles`), a department head (`departments.set_head`), a person's status (`people`); never an `Assignment` row written directly. Each takes a reason and ends the person's sessions |
| What a ticket's page shows | `Ticket.stage()` (review, work or resolve), which core-api chooses; while it is review, staff moves and public replies are refused (`ticket_in_review`). Admin-console `app/tickets/[id]/` and `components/ticket/` only show it |
| A ticket's status | `lifecycle.system_move` from pipeline code, `lifecycle.move` for a person: never `ticket.status = …` (ADR-0028) |
| What a workflow action can do | `apps/lifecycle/services/actions.py` (a handler and an `ActionCode`); rules and events in `domain/rules.py` |
| SLA targets, hours, holidays | Data: `/admin/settings/sla` (a workflow admin or manager drafts and activates a policy, ADR-0043), calendars and holidays; percentages in `thresholds.yaml` `sla`. Clocks change only through `sla_clocks`, called by the engine after a status change |
| A customer company or its tier | Admin → Settings → Customers (a manager, with a reason, ADR-0048 decision 11); what each tier raises the starting priority to is `sla.tier_floor` in `thresholds.yaml`. Membership stays in Keystone; the router never reads the customer |
| Who gets a ticket | `assignment.assign_after_handoff` after the decision is carried out (pipeline, review decisions), `take` / `reassign` for people; never `ticket.assigned_to = …` in new code. Team ownership of categories is data (`team_categories`). A team is a department (ADR-0067): its active support staff take its tickets, its head leads it; who is in it is `departments.place`, never a membership row |
| The category set | Rows in `ticket_categories` (ADR-0049): name and order in Admin → Settings → Categories; description and `is_routable` there too, by a manager with a reason (`categories:define`), since a description is what Jev reads; `is_security`, `is_private`, `is_active` and a new row by pull request. Jev is offered the active rows (`category.v3` holds only the instructions); security is the `is_security` flag, never the slug |
| How a tag's description is tested, or when a tag may go live | `CategoryEvalRunService` in `apps/categories/services/eval_runs.py`, numbers in `thresholds.yaml` `tag_tuning` (ADR-0085); "improved" is decided by the tickets fixed and broken (`_Comparison` in ai-engine's `optimizer.py`), never by confidence; a tag with no owning team can't go live (`CategoryConfig.edit`) |
| The workflow a ticket enters at handoff | The workflow's triggers, on its diagram (Admin → Settings → Workflows › a workflow, `workflows:manage`, a reason on every change, ADR-0058): the most specific active trigger matching the category, the latest routing decision's branch and the priority wins; else the default. A change that leaves two workflows tied on a ticket is refused. Blocked and escalated tickets enter theirs too; the Security, Mass incident, High priority and Human-reviewed workflows and their triggers are seeded by `lifecycle/0011` (ADR-0061). The choice is `select_workflow` in `apps/lifecycle/domain/selection.py`, the move `lifecycle.enter_handoff_workflow` at handoff, never a `workflow_status` write |
| A comment on a ticket | `comments.add` (or `by_staff`), which masks inline and holds a mask-failed one for review; never `TicketComment.objects.create` with raw text |
| What a chat question tells the model about earlier turns | `Conversations.prior_turns` (which turns count) and `requester:` in `thresholds.yaml`; ai-engine's `TicketMasked.earlier_turns()` (how they read) and `propose.v*` / `hyde_draft.v*`. Never the router or a signal (ADR-0034) |
| What happens to a mass incident's tickets | `incidents.confirm` / `resolve` / `unlink` in `apps/incidents/services/incidents.py`; never `ticket.incident = …` or a status write. Close-all moves each ticket with `lifecycle.automatic_move` |
| A security event | `security_alerts.raise_(AlertKind…)`, which writes the `security_alert` audit row and the alert together; never `AuditLog.objects.record("security_alert", …)` |
| What a report counts or who may read it | `apps/reports/services/reports.py` (`Reports`, scope in `team_scope`); a new fact goes on `TicketFacts` and `ReportFacts.facts_of`; shadow agreement only through `rollout_metrics.shadow_agreement` |
| What an agent turn hands off with, or what it may do while its flag is off | `apps/agent/services/turns.py`, with the reason in `ReasonCode` and its text in `domain/vocabulary.py`; the flag is checked at `start` and again at `run`, never only at `start` |
| Who is told about an event | `notifier.emit(event, ticket, Notice(...))` from the service that owns the event, never `router.py` or the routing step; new events go in the catalog (`apps/notifications/domain/vocabulary.py`) and its seed migration |
| When a runbook runs by itself | A plan version (Admin → Settings → Runbooks › a runbook › Automation): its context is predicates over `BELIEFS` only (`apps/plans/domain/beliefs.py`), linted by `predicates.lint`; a person may type a limit, the drafter may not (`lint(drafted=True)`, ADR-0081); the fixed guards are code (`selection.guard` on the ticket, `selection.may_act_on` on the resource, which refuses a server someone turned off, by the `server.power` cue; only the ticket's first hand-off counts, `CueRunQuerySet.of_first_handoff`, and nobody is asked first, ADR-0083), never plan rows; `Plan.covered` limits a version to the values it was approved on. Approve runs core-api's replay against the `plans:` floors in `thresholds.yaml`; a runbook's first plan comes from `PlanLoops.draft`, on a person's press once `plans.min_runs_to_draft` tickets were fixed by its runs (`History.started`: a server started any other way leaves its ticket out, ADR-0083); a suggestion becomes a draft only through `PlanLoops.choose`, on a person's press (ADR-0082); never a path around `Plans.approve`, the shadow period or `Intentions.judge`; a plan that keeps failing goes back to watching by itself (`Plans.pause_if_failing`) |
| What a runbook does, or who may run it | Data: Admin → Settings → Runbooks (a workflow admin's change is live at once, ADR-0043); grantable groups in `ITSM_GRANTABLE_GROUP_PREFIXES`; executor code in `apps/itsm_mock/clients/executors.py`. Never a path around `runbooks.execute` and the worker's `runbooks.run`, which both refuse a run no person started (ADR-0072); the only run no person started is a live plan's, row above (ADR-0079). Staff run a cloud runbook only on a server the ticket's hand-off linked, with `infra:operate` (`InfraExecutor`, ADR-0083) |
| What the agent may do in the cloud | A cloud route's tier in `apps/infra/views.py` (staff `/api/infra/*` over every project, customer `/api/requester/infra/*` over only the caller's own); a change only through `InfraChanges` (`changes.py`), which sends it once and records a lost answer as `outcome_unknown`. A new tool goes in ai-engine `agent/tools/infra.py` with its route's tier (`test_every_tool_s_tier_is_its_route_s`, in the trace suite, in the offline gate) |
| How a turn's calls are counted | `AgentTurn.objects.count_step`, called by the gate in `apps/accounts/permissions.py`: each call names its step (`X-Agent-Step`) and counts against its tier's cap; only a write opens free reads in its step (capped by `agent.max_free_reads_per_step`), and a step above the surface's step cap is refused |
| What a query may ask, or what a reply says about it | Caps in `thresholds.yaml` `infra:`; the checks in `domain/queries.py` and, for raw PromQL, `domain/promql.py` (Prometheus parses, core-api checks and scopes, never the text as sent); the receipt and the missing-source line in `services/recording.py`, shown as `AgentTurnOut.queries` and `warnings` in `turn.language()`, never written by the model |
| Which cues a category's tickets read at handoff | Data: Admin → Settings → Categories › Edit cues (`categories:cues`, a reason, ADR-0074), stored in `category_cue_templates` and read by `CueProfiles.baseline`; only templates in `BASELINE_OFFERED` (no resource or request needed) may be carried, and a template's own code stays in `apps/infra/domain/cues.py`. Evidence on the ticket adds to it |
| Whether a cue shows something wrong, or how a re-check compares | `concern` and `compare` in `apps/infra/domain/verdicts.py` (pure, from stored evidence); the re-check is `Cues.recheck` (ADR-0075), its cooldown `cues.recheck_cooldown_seconds`; the console only shows `cue.concern` and `cue.change`, never its own rule |
| What a ticket's cues read | `apps/infra/domain/cues.py` (templates) and `Enrichment` in `services/cues.py` (the reporter's picks first, then names in the text); behind the `ticket_cues` flag, run only by `Cues` on the `infra` queue |
| What a chat pick records | `Cues.pick`, from `POST /api/requester/infra/picks`, only on the person's press: a pick belongs to the turn its press sent (`infra_resource_picks`, unique on turn and resource), and a ticket takes the picks after the conversation's previous hand-off turn up to its own (`ResourcePickQuerySet.of_ticket`) |

**Workflows** (`.claude/skills/`, usage in [`.claude/README.md`](.claude/README.md)):
`/feature` for any feature change, in any service · `/review` before a PR ·
`/refactor` for behaviour-preserving cleanup in any Python service. The
repo-wide style guide is `.claude/skills/refactor/references/readability.md`.

DB fields: edit the model, then `makemigrations` / `migrate` via
`services/core-api/manage.py`. Table and column names mirror the spec DDL via
`db_table` — keep that alignment, `infra/migrations/sql/` is written against
those exact names. Things the ORM can't express go in `infra/migrations/sql/`
applied via `RunSQL` in `apps/dbextras/migrations/` (the core-api Dockerfile
copies that directory — a new SQL file that isn't copied fails at container start).

## Current state

- **Live by default** (ADR-0051, the owner's choice for the R&D stage): a
  branch acts exactly when its F9 rollout flag is on, and every flag starts
  on, the agent's included. A manager or security turns one off in Admin →
  Rollout, or all at once (`POST /api/rollout/off`, `manage.py rollout_off`);
  a held-back decision is recorded while a person handles the ticket
  (`RoutingDecision.was_held_back()`). `SHADOW_MODE` and
  `routing_decisions.shadow_mode` are gone. This skips spec §14's P1 phase.
  `thresholds.yaml` changes by pull request, with no approval check
  (ADR-0044). Tests hold a branch back with `apps.rollout.testing.flags_off(...)`.
- **Demo KB is English AWS documentation** (`demo_kb/`: every page of 12 AWS
  guides, 3,542 pages), loaded by `manage.py load_demo_kb`.
  Demo tickets and the golden set are English. The snapshot is frozen: pages
  are checked against `manifest.json`, and each answer-authority approval in
  `curation.json` is pinned to the SHA-256 of the reviewed text. Every low-
  and medium-risk page is approved (2,892 of 3,542, ADR-0027, a departure
  from spec §14 P4); high-risk pages are not.
- **Eval gates** ([`evals/HISTORY.md`](evals/HISTORY.md)): the last full run
  (2026-12-23 (1), `propose.v12`, `rerank_choice.v1`) measured retrieval
  recall@5 **0.924**, refusal and injection 1.00. Per-category F1, re-run on
  ADR-0080's fix with 19 corrected labels (2026-12-24, `category.v3`), **fails on
  storage (0.82, 7 cases) and billing (0.80, 8 cases)** against 0.85; the other
  categories pass. The auto-reply precision gates retired with the branch
  (ADR-0060); `test_end_to_end` reports branch accuracy over the golden cases
  whose expected branch still exists, and about 600 cases still labelled
  `auto_reply` or `clarify` await a relabel by a reviewer other than the author.
  `category.v2` was
  written against the golden set, so it still needs a held-out check. 59
  drafted tickets carry a reviewed category (`evals/golden/SCHEMA.md`). Record
  every full run in `evals/HISTORY.md`; runs before the 2026-10-01 baseline
  are in `evals/HISTORY-archive.md`, read-only.
- **No trust score** (ADR-0071): a doubt is the first failed plain comparison
  (the retrieval floor, the category bar, a non-routable category, the LLM's
  `insufficient_context`), recorded as the decision's reason.
  ADR-0051 makes every branch live before the floor and the category bar are
  calibrated, a guardrail the owner relaxed for the R&D stage (TODO 28).
- **Retrieval drafts first** (HyDE, ADR-0021): `draft_answer` has
  the chat model write the passage it expects would answer the ticket;
  retrieval fuses vector search on the ticket with BM25 and vector search on
  the draft, and each page's chunks nearest the draft join the pool. The
  cross-encoder and Jev still score against the ticket. A failed draft is a
  500 → HITL. Each model job has its own setting: the proposal
  `CHAT_CLIENT_PROVIDER`, the draft `DRAFT_CLIENT_PROVIDER`, PII NER
  `NER_CLIENT_PROVIDER` (raw text leaves only with `deepseek` there,
  ADR-0019), the agent `AGENT_CLIENT_PROVIDER`. The template ships
  `deepseek` for all four (a copy needs `CLOUD_API_KEY`; vllm-chat can stay
  stopped, CI pins them to `vllm`). Drafting on DeepSeek (ADR-0022): recall@3
  0.866 vs 0.816 on Qwen.
- **The retrieval gate is recall@5** since 2026-10-12, as spec §12.2 names
  it: the proposal is shown Jev's top 5 (`RERANK_TOP_N=5`). Latest, entity
  graph and DeepSeek drafting: recall@5 0.900, recall@3 0.866 (reported,
  ungated). `report.py`'s baseline comparison still reads recall@3:
  changing `baseline.json` needs a reviewer other than the author.
- Every run shortlists, then reranks: the shortlister, a cross-encoder (`vllm`,
  bge-reranker-v2-m3; `lexical` for CI/offline), orders the fused candidates plus
  link-expanded chunks, and **Jev**, the reranker (hosted, needs `JEV_API_KEY`),
  answers one choice question over its top 15 (`RERANK_POOL`, ADR-0026):
  each chunk's probability is its score, and `none` is below the
  floor. The agent's KB search shows a page only when Jev chose it with
  confidence ≥ `retrieval.min_rerank_confidence` (0.9 🔧, ADR-0053). The floor reads Jev's passages' total
  (`retrieval.floor` 0.6 🔧, chosen 2026-10-14 from golden-set data).
  Every ticket's
  *masked* text goes to Jev's API.
- **Jev also chooses the category** (ADR-0017): `classify_category`
  asks it one choice question after reranking; the router routes to that
  choice's team whatever its confidence, recording a doubt as the reason
  (`classification.min_confidence` only labels, ADR-0066).
  Its yes/no question per category (`category_tag.v1`) only adds extra tags, never the
  category (ADR-0080). The LLM no longer proposes a category (`propose.v8`). A Jev failure, reranking or
  category, is a 500 → the fallback team, `ai_engine_unavailable`, never another classifier.
- **Triage routes; the agent answers** (ADR-0060): the router has four
  branches (`block`, `escalate`, `hitl`, `auto_route`) and the LLM proposes
  `no_runbook`, `runbook` or `insufficient_context` (`propose.v12`). Every
  ticket comes from the chat agent (ADR-0059) or a late reopen; there is no
  submit route. A hand-off the person confirmed (`agent_needs_staff`,
  `agent_unresolved`) is routed like any ticket; every other `agent_*` reason
  routes with that reason recorded, except the attack and personal-data ones,
  which security holds, as it does a mask-failed ticket (ADR-0066). Chat tickets are never held for the requester.
- **Chat memory** (phase 2 F3, ADR-0034, accepted 2026-10-26): a chat question
  carries up to 6 earlier *decided* turns of the same conversation and
  requester, masked, to the draft and proposal prompts only
  (`hyde_draft.v3`, `propose.v12`), each as its masked question. A blocked or mask-failed turn ends the
  conversation. The multi-turn suite went with auto-reply (ADR-0060); no eval
  has run on the two prompts yet (TODO 15).
- PII quarantine **read** path is done (phase 2 F5): `PiiReveal.reveal()` in
  `apps/tickets/services/pii_reveal.py` is the only `decrypt()` caller
  (`test_decrypt_has_one_caller`). **Never add another caller of the PII `crypto.decrypt()`; anything
  that needs a raw value goes through `PiiReveal`, which writes the `PiiAccessLog`
  row in the same transaction, with a reason.**
- Golden set is **synthetic**. A passing eval means "the wiring didn't regress,"
  never "the model is good."

## Gotchas

| Symptom | Cause |
|---|---|
| `Failed to spawn: pytest` | `uv sync` instead of `uv sync --all-packages` — the root project has no deps of its own |
| `ModuleNotFoundError: tests.*` on a whole-workspace run | core-api and ai-engine both have a package named `tests`. Handled by `--import-mode=importlib` in root `pyproject.toml` — don't remove it |
| Every ticket `mask_failed` | ai-engine is down, or vllm-chat isn't reachable from it, or ai-engine's `CHAT_MODEL` doesn't match what it serves. **Never "fix" this by treating NER failure as no-PII-found** |
| Submit hangs ~120s | Connect and read timeouts collapsed into one. Deliberately separate: 3s connect, 120s read (a cold model load legitimately takes 15–20s) |
| Every generation check ✗ | No LLM ran — refuse-before-LLM. Read the reason code |
| Unaccented Vietnamese matches nothing | Diacritic folding (`LexicalShortlister._tokenize`) regressed; `đ`/`Đ` need special handling |
| Port 5432/6379 fails | Host ports are **5434** / **6380** |
| Every API call 401s with a token that looks valid | The token was not issued by `/api/auth/login` (no `sid`) or its sign-in ended: `SessionAuth` refuses both (ADR-0029). Tests sign in with `api_as`, scripts with `/api/auth/login` |
| `pg_search must be loaded via shared_preload_libraries`, or migrate fails at `dbextras.0003` | Postgres is the stock pgvector image, or started without the preload flag. Use compose's `db` (built from `infra/db/Dockerfile`, ADR-0013). Retrieval no longer runs BM25 on the ticket (ADR-0020), but the index and its migration stay |
| `core-api` exits at boot | `thresholds.yaml` missing or malformed — parsed into a Pydantic model at startup on purpose |
| `ImproperlyConfigured: X is not set` (core-api), `Field required` on `Settings` (ai-engine), or compose's `required variable X is missing a value` | No root `.env` (`cp .env.example .env`), or yours predates X: copy its line from `.env.example`. A new setting goes in `.env.example` too; never a default in code |
| Behaviour differs from a teammate's on the same commit (prompt, model, top-k) | Your `.env` holds an old value that `.env.example` has since changed: diff the two |
| Frontend types out of sync | Re-run `gen_typescript.py` |
| `ModuleNotFoundError: config.settings.dev` (or `.prod`) | Renamed to `config.settings.development` / `.production`; update `DJANGO_SETTINGS_MODULE` |
| mypy: `ImproperlyConfigured` / plugin can't load settings | The django-stubs plugin imports `config.settings.test` (set in `[tool.django-stubs]`). Run `uv run mypy` from the repo root (or `make typecheck` in core-api) after `uv sync --all-packages`, not `uvx mypy`, which has no Django |
| Tempted to annotate `objects`, `<fk>_id` or a reverse manager on a model | Don't: the django-stubs plugin infers managers, `_id` fields and related managers. Those declarations were pyright-era workarounds |
| `column "id" is of type bigint but expression is of type uuid` on a dev DB | The `db_data` volume was migrated before a `0001_initial` was rewritten in place (the UUID change). Django tracks migrations by name and won't re-run it. Reset the volume (`docs/onboarding.md` step 7); don't write a migration to patch a dev DB |
| A `vllm-*` container dies with `Engine core initialization failed` | CUDA out of memory: the three servers share one GPU. Fractions and start order: `docs/onboarding.md` step 2 |
| New model has a bigint `id`; `test_every_model_has_a_uuid_primary_key` fails | Inherit `apps.core.models.BaseModel`, which declares `id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)` (ADR-0011). `DEFAULT_AUTO_FIELD` is still `BigAutoField`, for Django's own tables |

## Comments and docstrings

Comments and docstrings say **what** a file, class or function does, in a
plain sentence: `"""Replaces the entity_graph rows with rows."""`. Not its
inputs and outputs (the signature has them), never **why** it is that way,
never **how** it does it. The why goes in the ADR (`docs/adr/`), the commit message, or
[`load-bearing.md`](.claude/skills/refactor/references/load-bearing.md); a
test guards it.

Older code still carries why-comments. Trim them when you touch that code, but
first make sure a comment's reason (especially a silent failure it names) is
recorded in an ADR or `load-bearing.md`; add the entry if it isn't.

## Testing conventions

Unit tests (core-api: a `tests/` package beside the code; ai-engine: `tests/`) protect logic; evals (`evals/suites/`) protect
behavior. A green unit suite says nothing about whether the model got worse.

- **Test the failure paths.** This system's correctness is mostly about what it
  does when things go wrong. A test that a degraded run reaches HITL with the
  right `reason_code` beats another happy-path assertion.
- **Name the test for the failure mode it prevents**
  (`test_a_failed_write_exits_1`). A docstring, if any, says what the test
  checks, like every other docstring; the why goes in the commit message or ADR.
- **Pin the invariant, not the implementation.**
  `test_no_router_input_carries_the_llms_self_confidence` survives any rewrite of
  the router; asserting a specific weight would not.
- **When a test surprises you, check the test.** It has been the wrong side of
  the argument here before.
- Prompt changes go through the eval gate exactly like code changes
  (`.github/workflows/eval-gate.yml`). That is why `evals/` lives in this repo.

## Before opening a PR

- [ ] `uv run pytest` passes
- [ ] `uv run mypy` is clean
- [ ] New behavior has a test; new *failure* paths do too
- [ ] No new magic numbers — did it go in `thresholds.yaml`?
- [ ] Schema change → both services if it's on the ai-engine wire, types regenerated, new fields defaulted
- [ ] New failure path → HITL with a specific `reason_code`
- [ ] Prompt change → evals run, and you can explain any metric movement
- [ ] Comments and docstrings say only **what**, no why or how; a reason they used to carry is in an ADR or `load-bearing.md`
- [ ] Changed documented behavior → updated the relevant `docs/` file (and `status.md` / `TODO.md` together)

Deliberately relaxing a guardrail? Say so explicitly in the PR description and
link the ADR you're arguing against. That pressure is expected — the point is
that it is a visible decision, not a quiet one.

## Docs

[`docs/README.md`](docs/README.md) is the ordered reading path. Key ones:
[architecture.md](docs/architecture.md) (the path of one ticket, stage by stage) ·
[glossary.md](docs/glossary.md) (the Vietnamese-derived domain vocabulary — read
this early, the codebase is dense with it) · [development.md](docs/development.md) ·
[testing.md](docs/testing.md) · [status.md](docs/status.md) (what is *verified
working* vs. merely has code) · [TODO.md](docs/TODO.md) ·
[runbooks/on-call.md](docs/runbooks/on-call.md) · [adr/](docs/adr/) (eighty-five
decisions, each written to survive being re-litigated — 0001 and 0003 at minimum;
0030–0038 come from the phase 2 pack, all accepted).
