"""The permission gates admit exactly whom the role and capability gates admitted (F14 §i)."""

import json
from itertools import chain, combinations
from pathlib import Path

import pytest

from apps.accounts.models import Capability, UserRole
from apps.accounts.permissions import gate_of
from apps.accounts.domain.catalog import (
    ADD_ON_ROLES,
    BASE_ROLES,
    SYSTEM_ROLE_PERMISSIONS,
    Permission,
)
from config.urls import api

SNAPSHOT = json.loads((Path(__file__).parent / "gate_snapshot.json").read_text())
WITHDRAWN_SINCE_SNAPSHOT = {
    "PUT /api/accounts/people/{username}/rights",
    "POST /api/chat/ask",
    "GET /api/chat/tickets",
    "POST /api/chat/conversations/{conversation_id}/end",
    "POST /api/chat/tickets/{public_id}/clarify",
    "POST /api/chat/tickets/{public_id}/create-ticket",
    "POST /api/tickets/submit",
    "POST /api/teams",
    "POST /api/teams/{slug}/members",
    "DELETE /api/teams/{slug}/members/{username}",
}

ADDED_SINCE_SNAPSHOT: dict[str, Permission] = {
    "POST /api/tickets/{public_id}/cues/recheck": Permission.INFRA_READ,
    "GET /api/tickets/{public_id}/solved-before": Permission.TICKETS_READ,
    "POST /api/tickets/{public_id}/solved-before/{source_id}/helped": Permission.TICKETS_READ,
    "DELETE /api/tickets/{public_id}/solved-before/{source_id}/helped": Permission.TICKETS_READ,
    "GET /api/tickets/{public_id}/brief": Permission.TICKETS_READ,
    "POST /api/tickets/{public_id}/brief": Permission.TICKETS_READ,
    "PUT /api/tickets/{public_id}/brief/{brief_id}/feedback": Permission.TICKETS_READ,
    "DELETE /api/tickets/{public_id}/brief/{brief_id}/feedback": Permission.TICKETS_READ,
    "POST /api/tickets/{public_id}/reply-drafts": Permission.TICKETS_COMMENT,
    "GET /api/tickets/{public_id}/reply-drafts/{draft_id}": Permission.TICKETS_COMMENT,
    "GET /api/infra/cue-templates": Permission.CATEGORIES_READ,
    "GET /api/plans": Permission.RUNBOOKS_CATALOG_READ,
    "GET /api/reports/runbooks": Permission.RUNBOOKS_CATALOG_READ,
    "GET /api/reports/runbooks.csv": Permission.RUNBOOKS_CATALOG_READ,
    "GET /api/plans/catalog": Permission.RUNBOOKS_CATALOG_READ,
    "POST /api/plans": Permission.RUNBOOKS_CATALOG_MANAGE,
    "POST /api/plans/preview": Permission.RUNBOOKS_CATALOG_MANAGE,
    "GET /api/plans/readiness": Permission.RUNBOOKS_CATALOG_READ,
    "POST /api/plans/{code}/versions": Permission.RUNBOOKS_CATALOG_MANAGE,
    "POST /api/plans/{code}/versions/{version}/approve": Permission.RUNBOOKS_EXECUTE,
    "POST /api/plans/{code}/versions/{version}/live": Permission.RUNBOOKS_EXECUTE,
    "POST /api/plans/{code}/versions/{version}/retire": Permission.RUNBOOKS_EXECUTE,
    "POST /api/plans/{code}/versions/{version}/take-over": Permission.RUNBOOKS_EXECUTE,
    "GET /api/plans/intentions": Permission.RUNBOOKS_CATALOG_READ,
    "POST /api/plans/loops": Permission.RUNBOOKS_CATALOG_MANAGE,
    "POST /api/plans/loops/draft": Permission.RUNBOOKS_CATALOG_MANAGE,
    "GET /api/plans/loops": Permission.RUNBOOKS_CATALOG_READ,
    "GET /api/plans/loops/{run_id}": Permission.RUNBOOKS_CATALOG_READ,
    "POST /api/plans/loops/{run_id}/choose": Permission.RUNBOOKS_CATALOG_MANAGE,
    "PUT /api/infra/categories/{slug}/cue-templates": Permission.CATEGORIES_CUES,
    "GET /api/teams/workload": Permission.TEAMS_READ,
    "GET /api/teams/overview": Permission.TEAMS_READ,
    "GET /api/tickets/summary": Permission.TICKETS_READ,
    "POST /api/tickets/{public_id}/put-back": Permission.TICKETS_TAKE,
    "POST /api/tickets/{public_id}/accept": Permission.TICKETS_TAKE,
    "GET /api/tickets/scopes": Permission.TICKETS_READ,
    "GET /api/tickets/{public_id}/reassign-options": Permission.TICKETS_REASSIGN,
    "GET /api/itsm/tickets/{public_id}/runbooks": Permission.RUNBOOKS_EXECUTE,
    "POST /api/itsm/tickets/{public_id}/runbooks/{code}/execute": Permission.RUNBOOKS_EXECUTE,
    "GET /api/lifecycle/event-rules/conditions": Permission.WORKFLOWS_READ,
    "GET /api/lifecycle/workflows/{workflow_id}/event-rules": Permission.WORKFLOWS_READ,
    "POST /api/lifecycle/workflows/{workflow_id}/event-rules": Permission.WORKFLOWS_MANAGE,
    "PATCH /api/lifecycle/event-rules/{rule_id}": Permission.WORKFLOWS_MANAGE,
    "DELETE /api/lifecycle/event-rules/{rule_id}": Permission.WORKFLOWS_MANAGE,
    "GET /api/lifecycle/workflows/{workflow_id}/event-rule-runs": Permission.WORKFLOWS_READ,
    "GET /api/lifecycle/workflows/{workflow_id}/idle-timers": Permission.WORKFLOWS_READ,
    "POST /api/lifecycle/workflows/{workflow_id}/idle-timers": Permission.WORKFLOWS_MANAGE,
    "PATCH /api/lifecycle/idle-timers/{timer_id}": Permission.WORKFLOWS_MANAGE,
    "DELETE /api/lifecycle/idle-timers/{timer_id}": Permission.WORKFLOWS_MANAGE,
    "GET /api/notifications/events": Permission.NOTIFICATIONS_WEBHOOKS_MANAGE,
    "GET /api/categories": Permission.CATEGORIES_READ,
    "POST /api/categories": Permission.CATEGORIES_DEFINE,
    "POST /api/categories/review-drift-sweep": Permission.CATEGORIES_DEFINE,
    "POST /api/requester/kb/search": Permission.REQUESTER_CHAT,
    "PATCH /api/categories/{slug}": Permission.CATEGORIES_MANAGE,
    "GET /api/categories/{slug}/readiness": Permission.CATEGORIES_READ,
    "GET /api/categories/{slug}/eval-runs": Permission.CATEGORIES_READ,
    "POST /api/categories/{slug}/eval-runs": Permission.CATEGORIES_DEFINE,
    "POST /api/categories/{slug}/eval-runs/generate-seeds": Permission.CATEGORIES_DEFINE,
    "GET /api/categories/{slug}/eval-runs/{run_id}": Permission.CATEGORIES_READ,
    "POST /api/categories/{slug}/eval-runs/{run_id}/apply": Permission.CATEGORIES_DEFINE,
    "GET /api/categories/report": Permission.CATEGORIES_READ,
    "GET /api/tags": Permission.CATEGORIES_READ,
    "GET /api/tags/report": Permission.CATEGORIES_READ,
    "POST /api/tags": Permission.CATEGORIES_DEFINE,
    "POST /api/tags/review-drift-sweep": Permission.CATEGORIES_DEFINE,
    "PATCH /api/tags/{slug}": Permission.CATEGORIES_MANAGE,
    "GET /api/tags/{slug}/readiness": Permission.CATEGORIES_READ,
    "GET /api/tags/{slug}/eval-runs": Permission.CATEGORIES_READ,
    "POST /api/tags/{slug}/eval-runs": Permission.CATEGORIES_DEFINE,
    "POST /api/tags/{slug}/eval-runs/generate-seeds": Permission.CATEGORIES_DEFINE,
    "GET /api/tags/{slug}/eval-runs/{run_id}": Permission.CATEGORIES_READ,
    "POST /api/tags/{slug}/eval-runs/{run_id}/apply": Permission.CATEGORIES_DEFINE,
    "POST /api/lifecycle/workflows/{workflow_id}/simulate": Permission.WORKFLOWS_READ,
    "POST /api/lifecycle/workflows/{workflow_id}/triggers": Permission.WORKFLOWS_MANAGE,
    "PATCH /api/lifecycle/workflows/{workflow_id}/triggers/{trigger_id}": (
        Permission.WORKFLOWS_MANAGE
    ),
    "DELETE /api/lifecycle/workflows/{workflow_id}/triggers/{trigger_id}": (
        Permission.WORKFLOWS_MANAGE
    ),
    "GET /api/lifecycle/triggers/preview": Permission.WORKFLOWS_READ,
    "POST /api/rollout/off": Permission.ROLLOUT_FLAG_OFF,
    "PUT /api/accounts/people/{username}/base-role": Permission.ACCESS_GRANT,
    "GET /api/access/holders": Permission.ACCESS_READ,
    "GET /api/access/me": Permission.SELF_PROFILE,
    "GET /api/access/people/{username}/access": Permission.ACCESS_READ,
    "GET /api/access/people/{username}/assignments": Permission.ACCESS_READ,
    "GET /api/access/people/{username}/explain": Permission.ACCESS_READ,
    "GET /api/access/permissions": Permission.ACCESS_READ,
    "GET /api/access/reviews": Permission.ACCESS_REVIEW_MANAGE,
    "GET /api/access/reviews/inbox": Permission.ACCESS_REVIEW_RESPOND,
    "GET /api/access/reviews/{campaign_id}": Permission.ACCESS_REVIEW_MANAGE,
    "GET /api/access/roles": Permission.ACCESS_READ,
    "GET /api/access/roles/{urn}": Permission.ACCESS_READ,
    "GET /api/accounts/people/{username}": Permission.ACCESS_PEOPLE_READ,
    "GET /api/org/departments": Permission.ORG_DEPARTMENTS_READ,
    "GET /api/org/departments/{code}": Permission.ORG_DEPARTMENTS_READ,
    "GET /api/org/departments/{code}/people": Permission.ORG_DEPARTMENTS_READ,
    "POST /api/org/departments/{code}/people": Permission.ORG_DEPARTMENTS_MANAGE,
    "GET /api/org/delegable-roles": Permission.ACCESS_GRANT_DELEGABLE,
    "GET /api/org/departments/{code}/grants": Permission.ORG_DEPARTMENTS_READ,
    "POST /api/org/departments/{code}/grants": Permission.ACCESS_GRANT_DELEGABLE,
    "POST /api/org/departments/{code}/grants/{assignment_id}/end": (
        Permission.ACCESS_GRANT_DELEGABLE
    ),
    "GET /api/requester/department-tickets": Permission.REQUESTER_DEPARTMENT_READ,
    "POST /api/agent/turns": Permission.AGENT_USE,
    "GET /api/agent/turns/{turn_id}": Permission.AGENT_USE,
    "GET /api/agent/conversations": Permission.AGENT_USE,
    "GET /api/agent/conversations/{conversation_id}": Permission.AGENT_USE,
    "DELETE /api/agent/conversations/{conversation_id}": Permission.AGENT_USE,
    "POST /api/agent/conversations/delete": Permission.AGENT_USE,
    "POST /api/agent/conversations/{conversation_id}/end": Permission.AGENT_USE,
    "GET /api/agent/actions": Permission.AGENT_USE,
    "POST /api/agent/actions/{action_id}/dismiss": Permission.AGENT_USE,
    "POST /api/agent/turns/{turn_id}/ticket": Permission.AGENT_USE,
    "POST /api/agent/turns/{turn_id}/ticket-draft": Permission.AGENT_USE,
    "PATCH /api/access/roles/{urn}": Permission.ACCESS_ROLES_MANAGE,
    "PATCH /api/accounts/people/{username}": Permission.ACCESS_PEOPLE_MANAGE,
    "PATCH /api/org/departments/{code}": Permission.ORG_DEPARTMENTS_MANAGE,
    "POST /api/access/assignments/{assignment_id}/confirm": Permission.ACCESS_GRANT,
    "POST /api/access/assignments/{assignment_id}/end": Permission.ACCESS_GRANT,
    "POST /api/access/assignments/{assignment_id}/extend": Permission.ACCESS_GRANT,
    "POST /api/access/people/{username}/assignments": Permission.ACCESS_GRANT,
    "POST /api/access/reviews": Permission.ACCESS_REVIEW_MANAGE,
    "POST /api/access/reviews/items/{item_id}/decide": Permission.ACCESS_REVIEW_RESPOND,
    "POST /api/access/reviews/{campaign_id}/close": Permission.ACCESS_REVIEW_MANAGE,
    "POST /api/access/roles": Permission.ACCESS_ROLES_MANAGE,
    "POST /api/access/roles/{urn}/retire": Permission.ACCESS_ROLES_MANAGE,
    "POST /api/accounts/people": Permission.ACCESS_PEOPLE_MANAGE,
    "POST /api/accounts/people/{username}/deactivate": Permission.ACCESS_PEOPLE_MANAGE,
    "POST /api/accounts/people/{username}/reactivate": Permission.ACCESS_PEOPLE_MANAGE,
    "POST /api/accounts/people/{username}/suspend": Permission.ACCESS_PEOPLE_MANAGE,
    "POST /api/org/departments": Permission.ORG_DEPARTMENTS_MANAGE,
    "POST /api/org/departments/{code}/archive": Permission.ORG_DEPARTMENTS_MANAGE,
    "POST /api/org/departments/{code}/move": Permission.ORG_DEPARTMENTS_MANAGE,
    "POST /api/org/import/departments": Permission.ORG_IMPORT,
    "POST /api/org/import/people": Permission.ORG_IMPORT,
    "GET /api/infra/projects": Permission.INFRA_READ,
    "GET /api/infra/servers": Permission.INFRA_READ,
    "GET /api/infra/servers/{server_id}": Permission.INFRA_READ,
    "GET /api/infra/volumes": Permission.INFRA_READ,
    "GET /api/infra/volumes/{volume_id}": Permission.INFRA_READ,
    "GET /api/infra/networks": Permission.INFRA_READ,
    "GET /api/infra/networks/{network_id}": Permission.INFRA_READ,
    "GET /api/infra/security-groups/{group_id}": Permission.INFRA_READ,
    "GET /api/infra/alerts": Permission.INFRA_READ,
    "GET /api/infra/alerts/silences": Permission.INFRA_READ,
    "GET /api/infra/catalog": Permission.INFRA_READ,
    "POST /api/infra/metrics/query": Permission.INFRA_READ,
    "POST /api/infra/metrics/promql": Permission.INFRA_READ,
    "POST /api/infra/logs/search": Permission.INFRA_READ,
    "POST /api/infra/traces/search": Permission.INFRA_READ,
    "GET /api/infra/traces/{trace_id}": Permission.INFRA_READ,
    "GET /api/infra/customers": Permission.INFRA_CUSTOMERS_MANAGE,
    "POST /api/infra/customers": Permission.INFRA_CUSTOMERS_MANAGE,
    "PATCH /api/infra/customers/{customer_id}": Permission.INFRA_CUSTOMERS_MANAGE,
    "GET /api/tickets/{public_id}/cues": Permission.INFRA_READ,
    "POST /api/tickets/{public_id}/cues/resources": Permission.INFRA_READ,
    "GET /api/requester/infra/projects": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/servers": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/servers/{server_id}": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/volumes": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/volumes/{volume_id}": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/networks": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/networks/{network_id}": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/alerts": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/alerts/silences": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/catalog": Permission.INFRA_READ_OWN,
    "POST /api/requester/infra/metrics/query": Permission.INFRA_READ_OWN,
    "POST /api/requester/infra/logs/search": Permission.INFRA_READ_OWN,
    "POST /api/requester/infra/traces/search": Permission.INFRA_READ_OWN,
    "GET /api/requester/infra/traces/{trace_id}": Permission.INFRA_READ_OWN,
    "POST /api/requester/infra/picks": Permission.INFRA_READ_OWN,
    "POST /api/requester/infra/help": Permission.REQUESTER_HELP_BOX,
    "POST /api/infra/servers/{server_id}/reboot": Permission.INFRA_OPERATE,
    "POST /api/infra/servers/{server_id}/hard-reboot": Permission.INFRA_OPERATE,
    "POST /api/infra/servers/{server_id}/start": Permission.INFRA_OPERATE,
    "POST /api/infra/servers/{server_id}/stop": Permission.INFRA_OPERATE,
    "POST /api/infra/volumes/{volume_id}/attach": Permission.INFRA_OPERATE,
    "POST /api/infra/volumes/{volume_id}/detach": Permission.INFRA_OPERATE,
    "POST /api/infra/security-groups/{group_id}/rules": Permission.INFRA_OPERATE,
    "DELETE /api/infra/security-groups/{group_id}/rules": Permission.INFRA_OPERATE,
    "POST /api/requester/infra/servers/{server_id}/reboot": Permission.INFRA_OPERATE_OWN,
    "POST /api/requester/infra/servers/{server_id}/start": Permission.INFRA_OPERATE_OWN,
    "POST /api/requester/infra/servers/{server_id}/stop": Permission.INFRA_OPERATE_OWN,
    "POST /api/kb/search": Permission.KB_PAGES_READ,
}


def routes() -> dict[str, Permission | None]:
    found: dict[str, Permission | None] = {}
    for prefix, router in api._routers:
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                gate = gate_of(operation.view_func)
                for method in operation.methods:
                    found[f"{method} /api{prefix.rstrip('/')}{path}"] = (
                        gate.permission if gate else None
                    )
    return found


def capability_sets():
    caps = list(Capability)
    return [
        frozenset(c)
        for c in chain.from_iterable(combinations(caps, n) for n in range(len(caps) + 1))
    ]


def new_admits(permission: Permission, role: UserRole, caps: frozenset[Capability]) -> bool:
    held = set(SYSTEM_ROLE_PERMISSIONS[BASE_ROLES[role]])
    for cap in caps:
        held |= SYSTEM_ROLE_PERMISSIONS[ADD_ON_ROLES[cap]]
    return permission in held


def test_every_snapshot_route_still_exists_with_a_gate_or_none():
    current = routes()
    kept = {k: v for k, v in SNAPSHOT.items() if k not in WITHDRAWN_SINCE_SNAPSHOT}
    assert set(kept) <= set(current)
    assert not WITHDRAWN_SINCE_SNAPSHOT & set(current)
    for key, old in kept.items():
        assert (old["roles"] is None) == (current[key] is None), key


def test_new_routes_are_listed_with_their_permission():
    current = routes()
    assert {k: current[k] for k in set(current) - set(SNAPSHOT)} == ADDED_SINCE_SNAPSHOT


@pytest.mark.parametrize("role", list(UserRole))
def test_old_and_new_gates_admit_the_same_people(role):
    current = routes()
    diffs = []
    for key, old in SNAPSHOT.items():
        if old["roles"] is None or key in WITHDRAWN_SINCE_SNAPSHOT:
            continue
        permission = current[key]
        assert permission is not None
        for caps in capability_sets():
            if role is UserRole.EMPLOYEE and caps:
                continue
            if role is UserRole.MANAGER:
                if not new_admits(permission, role, caps):
                    diffs.append((key, role.value, sorted(c.value for c in caps), True))
                continue
            before = role.value in old["roles"] or bool(
                {c.value for c in caps} & set(old["capabilities"])
            )
            if before != new_admits(permission, role, caps):
                diffs.append((key, role.value, sorted(c.value for c in caps), before))
    assert diffs == []


def test_manager_holds_every_permission():
    from apps.accounts.domain.catalog import SystemRole

    assert SYSTEM_ROLE_PERMISSIONS[SystemRole.MANAGER] == frozenset(Permission)
    for role in SystemRole:
        assert SYSTEM_ROLE_PERMISSIONS[role] <= SYSTEM_ROLE_PERMISSIONS[SystemRole.MANAGER]


def test_every_permission_urn_is_well_formed_and_unique():
    from apps.accounts.domain.catalog import is_permission_urn

    values = [p.value for p in Permission]
    assert len(values) == len(set(values))
    assert all(is_permission_urn(v) for v in values)
    assert all(p.label for p in Permission)


def test_system_role_urns_are_well_formed():
    from apps.accounts.domain.catalog import SystemRole, is_role_urn

    assert all(is_role_urn(r.value) and ":system:" in r.value for r in SystemRole)
    assert set(SYSTEM_ROLE_PERMISSIONS) == set(SystemRole)


def test_an_employee_role_holds_no_staff_only_permission():
    from apps.accounts.domain.catalog import SystemRole

    assert not [p for p in SYSTEM_ROLE_PERMISSIONS[SystemRole.EMPLOYEE] if p.staff_only]
