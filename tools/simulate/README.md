# Simulated weeks at a cloud vendor

Acts out a cloud vendor's support desk and its customers, day after day,
through the same HTTP calls the admin console and the chat app make. Every
person signs in through Keycloak's login page and holds a real ADR-0029
session. Nothing writes to the database directly, except the shift between
days (ADR-0070).

```bash
uv run python -m tools.simulate --days 3 --scale smoke --think 0.2   # a short run
uv run python -m tools.simulate                                      # 14 days, ending today
uv run python -m tools.simulate --from-day 4                         # the same 14 days, from day 4 on
```

It needs the full stack with the `vllm`, `sso` and `infra` profiles up, a
`JEV_API_KEY` and a DeepSeek key (`CLOUD_API_KEY`). Each ticket calls DeepSeek
and Jev, and so does each message the voice writes the first time, so a run
costs real API credit. It writes to the dev database like real users would;
run it on a stack you don't mind filling.

## Who

`cast.py` holds two groups of people:

- **The vendor's support staff,** in support layers: L1 (service desk), L2
  (compute, storage, network, identity and billing specialists), L3
  (platform engineering), and Security on its own, with a head per layer,
  managers, an incident manager, a workflow admin and a KB editor (the
  layers come from the migration `teams/0011_support_layers`). One person is
  hired during the run and one leaves.
- **Customers** at the four Keystone companies in cloud-sim's seed (Sao Mai,
  Hoa Binh, Phuong Nam, Kim Long). Each has a tier, projects, a temperament
  and a language. A customer's Keycloak id is their Keystone subject, so their
  cloud pages show their own servers.

## What people say

`voice.py` has DeepSeek write each message in the person's voice from a short
brief: questions, follow-ups, replies, staff notes, broadcasts, KB pages and
rating comments. What it writes is cached in `runs/voice-cache.json`, so a
rerun costs nothing for text. With no key, `--no-voice` or a failed call, it
uses the scripted text in `cast.py`. A sensitive request (a pasted password,
a card number, a prompt injection) must keep its payload word for word, or the
script is used instead.

## When

`schedule.py` lays out the days, ending today:

- Day 1 sets the vendor up: accounts, departments, customers and tiers, an SLA
  policy and holidays, a workflow with a trigger, an event rule and an idle
  timer, a runbook, notification settings and a webhook.
- Then a weekly rhythm. Mondays and month ends are busier, and weekends have
  one on-call pair and a few enterprise questions.
- Working days carry one special event in turn:

  | Event | What happens |
  |---|---|
  | Security | Pasted secrets, an injection |
  | Outage | A cloud-sim scenario that customers notice; the incident run end to end; a rollout branch held back |
  | Cloud changes | Customers press buttons; a refusal opens the Help Box; staff confirm changes on tickets; runbooks |
  | Knowledge | Gap report, draft, changes requested, approval, authority queue, graph |
  | Staffing | A new hire's first day |
  | Access | Custom role, access review, delegation, a leaver |
  | Second outage | Another scenario, with an incident reopen |
  | Org | A pilot team, a tier upgrade, a category description, a suspension |

- Fridays add the week's reports and CSVs. The last day wraps up.

`company.py` acts out each day from the scenes in `scenes/`. A refusal never
stops the run: it becomes a **finding** in the report. After each day,
`shift_sim_time` moves that day back to its date (`--shift docker` runs it in
the `core-api` container; `local` runs it with the root `.env`; `none` skips
it).

## Coverage

`routes.txt` is the API's route list. `coverage.py` names the routes no scene
calls on purpose, each with its reason. `tests/test_simulate.py` fails when a
route is neither called by a scene nor left out. The report lists every route
a run missed.

Refresh `routes.txt` after adding a route. From `services/core-api`:

```bash
uv run python -c "import django; django.setup(); from config.urls import api; [print(m.upper(), p) for p, ops in api.get_openapi_schema()['paths'].items() for m in ops]" > ../../tools/simulate/routes.txt
```

## Output

`tools/simulate/runs/<timestamp>/` (git-ignored) holds two files:

- `report.md`: coverage, voice counts, tickets and how triage decided them,
  findings by day, action counts, and the story.
- `calls.jsonl`: every request.

Settings come from the root `.env`:

- `OIDC_SERVER_URL` and the `KEYCLOAK_BOOTSTRAP_ADMIN_*` pair, for creating
  accounts.
- `CLOUD_API_KEY`, `CLOUD_BASE_URL` and `CLOUD_MODEL`, for the voice.
- `SIM_API_URL`, `SIM_ADMIN_ORIGIN`, `SIM_CHAT_ORIGIN` and `SIM_CLOUD_URL`,
  which override the local defaults.
