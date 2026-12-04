"""Which API routes a run called, and which no scene calls on purpose."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

ROUTES_FILE = Path(__file__).with_name("routes.txt")

# Routes no person in the simulation calls, and why.
LEFT_OUT = {
    "POST /api/auth/login": "everyone signs in through Keycloak",
    "POST /api/auth/oidc/backchannel-logout": "Keycloak calls it, not a person",
    "POST /api/auth/logout-everywhere": "ends every session the run holds",
    "POST /api/itsm/executions/{}/callback": "n8n calls it, not a person",
    "POST /api/lifecycle/action-runs/{}/callback": "n8n calls it, not a person",
    "POST /api/lifecycle/tickets/{}/change-workflow": "moves a ticket out of its workflow; only for repairs",
    "DELETE /api/lifecycle/workflows/{}": "would delete a workflow tickets sit in",
    "DELETE /api/lifecycle/statuses/{}": "would move tickets between statuses",
    "DELETE /api/lifecycle/transitions/{}": "editing the default workflow's shape is out of scope",
    "PATCH /api/lifecycle/transitions/{}": "editing the default workflow's shape is out of scope",
    "PATCH /api/lifecycle/statuses/{}": "editing the default workflow's shape is out of scope",
    "POST /api/lifecycle/statuses/{}/position": "a diagram drag",
    "POST /api/lifecycle/workflows/{}/statuses/reorder": "a diagram drag",
    "POST /api/lifecycle/workflows/{}/adopt": "rewrites a workflow from another",
    "PATCH /api/lifecycle/workflows/{}": "editing the default workflow's shape is out of scope",
    "PATCH /api/lifecycle/fields/{}": "editing the default workflow's shape is out of scope",
    "DELETE /api/lifecycle/fields/{}": "editing the default workflow's shape is out of scope",
    "PATCH /api/lifecycle/workflows/{}/triggers/{}": "a trigger change can tie two workflows",
    "DELETE /api/lifecycle/workflows/{}/triggers/{}": "a trigger change can tie two workflows",
    "PATCH /api/lifecycle/event-rules/{}": "the rule the run adds stays as it is",
    "DELETE /api/lifecycle/event-rules/{}": "the rule the run adds stays as it is",
    "PATCH /api/lifecycle/idle-timers/{}": "the timer the run adds stays as it is",
    "DELETE /api/lifecycle/idle-timers/{}": "the timer the run adds stays as it is",
    "DELETE /api/sla/calendars/{}/holidays/{}": "holidays are only added",
    "POST /api/sla/calendars": "the run tunes the one calendar",
    "PATCH /api/sla/policies/{}": "a policy is drafted fresh rather than edited",
    "POST /api/kb": "pages come from drafts, never a direct write (ADR-0036)",
    "DELETE /api/notifications/webhooks/{}": "the run's webhook stays for later runs",
    "POST /api/rollout/off": "turns every branch off at once; the run holds one back",
    "POST /api/tickets/{}/sla/rebuild": "a repair tool",
    "POST /api/org/import/departments": "departments already exist (ADR-0067)",
}

PLACEHOLDER = re.compile(r"\{[^}]*\}")


def template(path: str) -> str:
    return PLACEHOLDER.sub("{}", path)


def load_routes() -> list[str]:
    """Every route as 'METHOD /path/{}', from the saved snapshot."""
    return [template(line.strip()) for line in ROUTES_FILE.read_text().splitlines() if line.strip()]


def matcher(route: str) -> re.Pattern[str]:
    method, _, path = route.partition(" ")
    pattern = re.escape(path).replace(re.escape("{}"), r"[^/]+")
    return re.compile(rf"^{method} {pattern}$")


def called(calls: Iterable[tuple[str, str]], routes: list[str]) -> set[str]:
    """The routes that `calls` (method, concrete path) hit."""
    patterns = [(r, matcher(r)) for r in routes]
    hit: set[str] = set()
    for method, path in calls:
        line = f"{method} {path.split('?')[0]}"
        for route, pattern in patterns:
            if pattern.match(line):
                hit.add(route)
                break
    return hit


def report(calls: Iterable[tuple[str, str]]) -> list[str]:
    """Markdown lines: how many routes the run called, and each it missed that is not left out on purpose."""
    routes = load_routes()
    hit = called(calls, routes)
    missed = [r for r in routes if r not in hit and r not in LEFT_OUT]
    lines = [
        f"{len(hit)} of {len(routes)} routes called; {len(LEFT_OUT)} left out on purpose; {len(missed)} missed.",
        "",
    ]
    lines += [f"- missed: `{r}`" for r in missed] or ["Nothing missed."]
    return lines
