"""What a ticket's enrichment reads from the cloud: zones and tags, request ids, the audit log,
service health, suspended accounts, the console and a failed server's fault."""

from __future__ import annotations

from typing import Any

from cloud_sim.api.audit import MAX_EVENTS
from cloud_sim.console import CLOUD_INIT_PASSWORD
from cloud_sim.faults import FaultKind
from cloud_sim.main import REQUEST_ID_HEADER
from cloud_sim.testing import TRANSITION_SEC, Sim


def _server(sim: Sim, name: str) -> dict[str, Any]:
    reply = sim.client.get(
        f"/compute/v2.1/servers/{sim.id_of('server', name)}", headers=sim.headers
    )
    server: dict[str, Any] = reply.json()["server"]
    return server


def _act(sim: Sim, name: str, body: dict[str, Any]) -> Any:
    path = f"/compute/v2.1/servers/{sim.id_of('server', name)}/action"
    return sim.client.post(path, json=body, headers=sim.headers)


def _events(sim: Sim, **params: Any) -> list[dict[str, Any]]:
    reply = sim.client.get(
        "/audit/v1/events", params={"limit": MAX_EVENTS, **params}, headers=sim.headers
    )
    assert reply.status_code == 200, reply.text
    events: list[dict[str, Any]] = reply.json()["events"]
    return events


def _fault(sim: Sim, kind: str, target_id: str | None) -> None:
    reply = sim.client.post("/sim/faults", json={"kind": kind, "target_id": target_id})
    assert reply.status_code == 201, reply.text


SAO_MAI = "8fed0033-eaa7-5729-9e9c-824134fb7ac2"

# --- zones, tags, request ids ---


def test_a_server_names_its_zone_and_tags(sim: Sim) -> None:
    server = _server(sim, "db-01")

    assert server["OS-EXT-AZ:availability_zone"] == "az-1"
    assert server["tags"] == ["env:prod", "workload:postgres"]


def test_a_volume_is_in_its_server_s_zone(sim: Sim) -> None:
    reply = sim.client.get(
        f"/volume/v3/volumes/{sim.id_of('volume', 'vol-erp-db-01')}", headers=sim.headers
    )

    assert reply.json()["volume"]["availability_zone"] == "az-2"


def test_every_openstack_answer_names_its_request_even_a_503(sim: Sim) -> None:
    ok = sim.client.get("/compute/v2.1/servers/detail", headers=sim.headers)
    _fault(sim, "api_unavailable", None)
    down = sim.client.get("/compute/v2.1/servers/detail", headers=sim.headers)

    assert ok.headers[REQUEST_ID_HEADER].startswith("req-")
    assert down.status_code == 503
    assert down.headers[REQUEST_ID_HEADER].startswith("req-")
    assert ok.headers[REQUEST_ID_HEADER] != down.headers[REQUEST_ID_HEADER]


def test_the_simulator_s_own_routes_carry_no_request_id(sim: Sim) -> None:
    assert REQUEST_ID_HEADER not in sim.client.get("/sim/health").headers


def test_the_region_is_listed(sim: Sim) -> None:
    reply = sim.client.get("/identity/v3/regions", headers=sim.headers)

    assert [r["id"] for r in reply.json()["regions"]] == ["sim-1"]


def test_a_role_assignment_names_the_person_s_own_role(sim: Sim) -> None:
    reply = sim.client.get(
        "/identity/v3/role_assignments",
        params={"user.id": "228ef86d-26bd-5874-bdbd-b1dc980e0ecc"},
        headers=sim.headers,
    )

    assert {a["role"]["name"] for a in reply.json()["role_assignments"]} == {"member"}


# --- the audit log ---


def test_a_change_is_logged_with_its_request_id_and_outcome(sim: Sim) -> None:
    reply = _act(sim, "db-01", {"reboot": {"type": "SOFT"}})

    (event,) = _events(sim, target_id=sim.id_of("server", "db-01"))
    assert event["request_id"] == reply.headers[REQUEST_ID_HEADER]
    assert (event["action"], event["outcome"], event["status"]) == ("reboot", "success", 202)
    assert event["project_id"] == sim.id_of("project", "saomai-prod")
    assert event["initiator"]["name"] == "smart-ticket-test"


def test_a_refused_change_is_logged_as_a_failure_with_its_status(sim: Sim) -> None:
    _act(sim, "db-01", {"os-stop": None})
    sim.clock.advance(TRANSITION_SEC)
    refused = _act(sim, "db-01", {"reboot": {"type": "SOFT"}})

    (event,) = _events(sim, request_id=refused.headers[REQUEST_ID_HEADER])
    assert refused.status_code == 409
    assert (event["action"], event["outcome"], event["status"]) == ("reboot", "failure", 409)


def test_a_change_to_a_missing_server_logs_nothing(sim: Sim) -> None:
    reply = sim.client.post(
        "/compute/v2.1/servers/nope/action", json={"os-stop": None}, headers=sim.headers
    )

    assert reply.status_code == 404
    assert _events(sim) == []


def test_reading_the_console_logs_nothing(sim: Sim) -> None:
    _act(sim, "db-01", {"os-getConsoleOutput": {"length": 5}})

    assert _events(sim) == []


def test_a_firewall_change_is_found_from_the_servers_it_guards(sim: Sim) -> None:
    group = next(g for g in sim.cloud.security_groups.values() if g.name == "web" and g.rules)
    rule = group.rules[0]
    guarded = next(s for s in sim.cloud.guarded_by(group))

    reply = sim.client.delete(f"/network/v2.0/security-group-rules/{rule.id}", headers=sim.headers)

    (event,) = _events(sim, target_id=guarded.id)
    assert reply.status_code == 204
    assert event["action"] == "remove_security_rule"
    assert event["target"]["id"] == group.id
    assert "from" in event["detail"]


def test_an_attach_is_found_from_the_volume(sim: Sim) -> None:
    volume = sim.id_of("volume", "vol-backup-01")
    path = f"/compute/v2.1/servers/{sim.id_of('server', 'app-01')}/os-volume_attachments"

    sim.client.post(path, json={"volumeAttachment": {"volumeId": volume}}, headers=sim.headers)

    assert [e["action"] for e in _events(sim, target_id=volume)] == ["attach_volume"]


def test_events_filter_by_project_and_time_and_come_newest_first(sim: Sim) -> None:
    _act(sim, "db-01", {"reboot": {"type": "SOFT"}})
    sim.clock.advance(TRANSITION_SEC)
    later = sim.clock.now
    _act(sim, "db-01", {"reboot": {"type": "HARD"}})
    _act(sim, "web-03", {"reboot": {"type": "SOFT"}})

    saomai = _events(sim, project_id=sim.id_of("project", "saomai-prod"))
    recent = _events(sim, since=later.isoformat())

    assert [e["action"] for e in saomai] == ["hard_reboot", "reboot"]
    assert [e["target"]["name"] for e in recent] == ["web-03", "db-01"]


def test_the_event_limit_is_capped_and_required(sim: Sim) -> None:
    too_many = sim.client.get(
        "/audit/v1/events", params={"limit": MAX_EVENTS + 1}, headers=sim.headers
    )
    missing = sim.client.get("/audit/v1/events", headers=sim.headers)

    assert too_many.status_code == 422
    assert missing.status_code == 422


def test_the_audit_log_needs_the_service_token(sim: Sim) -> None:
    assert sim.client.get("/audit/v1/events", params={"limit": 5}).status_code == 401


def test_a_reset_empties_the_audit_log(sim: Sim) -> None:
    _act(sim, "db-01", {"reboot": {"type": "SOFT"}})
    sim.client.post("/sim/reset")

    assert _events(sim) == []


def test_a_change_made_in_the_cloud_s_own_console_names_the_person_and_brings_its_fault(
    sim: Sim,
) -> None:
    app = sim.id_of("server", "app-01")
    reply = sim.client.post(
        "/sim/changes",
        json={
            "target_id": app,
            "action": "resize",
            "detail": "m1.large → m1.small",
            "user": "lan.nt",
            "fault": {"kind": "cpu_saturation", "target_id": app},
        },
    )

    (event,) = _events(sim, target_id=app)
    assert reply.status_code == 201
    assert (event["action"], event["initiator"]["name"]) == ("resize", "lan.nt")
    assert sim.cloud.has_fault(FaultKind.CPU_SATURATION, app)


def test_a_change_naming_an_unknown_person_or_resource_is_404(sim: Sim) -> None:
    app = sim.id_of("server", "app-01")
    for body in (
        {"target_id": app, "action": "resize", "detail": "", "user": "nobody"},
        {"target_id": "nope", "action": "resize", "detail": ""},
    ):
        assert sim.client.post("/sim/changes", json=body).status_code == 404
    assert _events(sim) == []


# --- service health ---


def _compute_state(sim: Sim, host: str) -> str:
    services = sim.client.get("/compute/v2.1/os-services", headers=sim.headers).json()["services"]
    return next(s["state"] for s in services if s["host"] == host)


def test_a_host_that_goes_down_shows_down_and_its_servers_stop_answering(sim: Sim) -> None:
    _fault(sim, "host_down", "compute-01")

    agents = sim.client.get("/network/v2.0/agents", headers=sim.headers).json()["agents"]
    with sim.cloud.reading():
        db = sim.cloud.servers[sim.id_of("server", "db-01")]
        app = sim.cloud.servers[sim.id_of("server", "app-01")]
        assert not sim.cloud.is_up(db)
        assert sim.cloud.is_up(app)
    assert _compute_state(sim, "compute-01") == "down"
    assert _compute_state(sim, "compute-02") == "up"
    assert next(a for a in agents if a["host"] == "compute-01")["alive"] is False
    assert _server(sim, "db-01")["status"] == "ACTIVE"


def test_an_unknown_host_takes_no_fault(sim: Sim) -> None:
    reply = sim.client.post("/sim/faults", json={"kind": "host_down", "target_id": "compute-99"})

    assert reply.status_code == 404


def test_every_zone_has_a_storage_backend(sim: Sim) -> None:
    services = sim.client.get("/volume/v3/os-services", headers=sim.headers).json()["services"]

    assert {s["zone"] for s in services if s["binary"] == "cinder-volume"} == {
        "az-1",
        "az-2",
        "az-3",
    }


# --- a suspended account ---


def test_a_suspended_account_is_disabled_and_refuses_changes(sim: Sim) -> None:
    _fault(sim, "account_suspended", SAO_MAI)

    project = sim.client.get(
        f"/identity/v3/projects/{sim.id_of('project', 'saomai-prod')}", headers=sim.headers
    ).json()["project"]
    domains = sim.client.get("/identity/v3/domains", headers=sim.headers).json()["domains"]
    refused = _act(sim, "db-01", {"reboot": {"type": "SOFT"}})
    other = _act(sim, "web-03", {"reboot": {"type": "SOFT"}})

    assert project["enabled"] is False
    assert next(d for d in domains if d["id"] == SAO_MAI)["enabled"] is False
    assert refused.status_code == 403
    assert other.status_code == 202
    assert _events(sim, request_id=refused.headers[REQUEST_ID_HEADER])[0]["status"] == 403


# --- the console and a failed server's fault ---


def test_the_console_shows_what_a_fault_does_and_the_last_lines_asked_for(sim: Sim) -> None:
    _fault(sim, "disk_full", sim.id_of("server", "db-01"))

    full = _act(sim, "db-01", {"os-getConsoleOutput": {}}).json()["output"]
    tail = _act(sim, "db-01", {"os-getConsoleOutput": {"length": 1}}).json()["output"]

    assert CLOUD_INIT_PASSWORD in full
    assert "No space left on device" in full
    assert tail.count("\n") == 1 and "No space left on device" in tail


def test_a_hung_server_s_console_shows_the_lockup(sim: Sim) -> None:
    _fault(sim, "server_hung", sim.id_of("server", "app-02"))

    output = _act(sim, "app-02", {"os-getConsoleOutput": {"length": 10}}).json()["output"]

    assert "soft lockup" in output


def test_only_a_server_in_error_shows_a_fault_with_its_stack_trace(sim: Sim) -> None:
    _fault(sim, "crash_loop", sim.id_of("server", "app-01"))

    failed, healthy = _server(sim, "app-01"), _server(sim, "app-02")

    assert failed["status"] == "ERROR"
    assert "Traceback" in failed["fault"]["details"]
    assert "fault" not in healthy


# --- scenarios that change the cloud ---


def test_a_scenario_step_records_its_change_before_its_fault(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/resize-squeeze")

    app = sim.id_of("server", "app-01")
    (event,) = _events(sim, target_id=app)
    assert (event["action"], event["initiator"]["name"]) == ("resize", "lan.nt")
    assert sim.cloud.has_fault(FaultKind.CPU_SATURATION, app)


def test_the_host_down_scenario_takes_its_host_down(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/host-down")

    assert _compute_state(sim, "compute-01") == "down"


# --- quotas, hosts, API keys, where requests came from ---


def test_compute_quotas_show_the_project_s_limits_and_use(sim: Sim) -> None:
    staging = sim.id_of("project", "saomai-staging")
    reply = sim.client.get(f"/compute/v2.1/os-quota-sets/{staging}/detail", headers=sim.headers)

    quotas = reply.json()["quota_set"]
    assert quotas["instances"] == {"limit": 1, "in_use": 1, "reserved": 0}
    assert quotas["cores"] == {"limit": 2, "in_use": 1, "reserved": 0}
    assert quotas["ram"]["in_use"] == 2048


def test_volume_quotas_show_use_only_when_asked(sim: Sim) -> None:
    pnp = sim.id_of("project", "pnp-prod")
    bare = sim.client.get(f"/volume/v3/os-quota-sets/{pnp}", headers=sim.headers)
    used = sim.client.get(
        f"/volume/v3/os-quota-sets/{pnp}", params={"usage": True}, headers=sim.headers
    )

    assert isinstance(bare.json()["quota_set"]["volumes"], int)
    assert used.json()["quota_set"]["volumes"]["in_use"] >= 1


def test_quotas_of_an_unknown_project_are_404(sim: Sim) -> None:
    for path in ("/compute/v2.1/os-quota-sets/nope/detail", "/volume/v3/os-quota-sets/nope"):
        assert sim.client.get(path, headers=sim.headers).status_code == 404


def test_quotas_and_hosts_need_the_service_token(sim: Sim) -> None:
    staging = sim.id_of("project", "saomai-staging")
    for path in (
        f"/compute/v2.1/os-quota-sets/{staging}/detail",
        f"/volume/v3/os-quota-sets/{staging}",
        "/compute/v2.1/os-hypervisors/detail",
    ):
        assert sim.client.get(path).status_code == 401


def test_a_hypervisor_counts_what_its_servers_use_and_goes_down_with_its_host(sim: Sim) -> None:
    _fault(sim, "host_down", "compute-03")
    reply = sim.client.get("/compute/v2.1/os-hypervisors/detail", headers=sim.headers)

    rows = {h["hypervisor_hostname"]: h for h in reply.json()["hypervisors"]}
    three = rows["compute-03"]
    placed = [s for s in sim.cloud.servers.values() if s.host == "compute-03"]
    assert three["state"] == "down" and rows["compute-01"]["state"] == "up"
    assert three["running_vms"] == len(placed)
    assert three["vcpus_used"] == sum(s.flavor.vcpus for s in placed)
    assert three["vcpus"] == 48


def _user_id(sim: Sim, name: str) -> str:
    return next(u.id for u in sim.cloud.users.values() if u.name == name)


def test_a_person_s_api_keys_show_when_each_expires(sim: Sim) -> None:
    reply = sim.client.get(
        f"/identity/v3/users/{_user_id(sim, 'lan.nt')}/application_credentials",
        headers=sim.headers,
    )

    keys = {c["name"]: c["expires_at"] for c in reply.json()["application_credentials"]}
    assert keys == {
        "ci-deploy": "2026-11-20T00:00:00+00:00",
        "nightly-backup": "2027-06-01T00:00:00+00:00",
    }


def test_api_keys_of_an_unknown_person_are_404(sim: Sim) -> None:
    reply = sim.client.get("/identity/v3/users/nope/application_credentials", headers=sim.headers)

    assert reply.status_code == 404


def test_a_refused_console_request_is_logged_as_a_failure_from_its_address(sim: Sim) -> None:
    app = sim.id_of("server", "app-01")
    reply = sim.client.post(
        "/sim/changes",
        json={
            "target_id": app,
            "action": "stop",
            "detail": "",
            "user": "lan.nt",
            "status": 403,
            "source_ip": "203.0.113.9",
            "repeat": 3,
        },
    )

    events = _events(sim, target_id=app)
    assert reply.status_code == 201
    assert len(events) == 3
    assert len({e["request_id"] for e in events}) == 3
    assert {(e["outcome"], e["status"]) for e in events} == {("failure", 403)}
    assert {e["initiator"]["host"]["address"] for e in events} == {"203.0.113.9"}


def test_a_change_without_an_address_shows_none(sim: Sim) -> None:
    app = sim.id_of("server", "app-01")
    sim.client.post("/sim/changes", json={"target_id": app, "action": "resize", "detail": ""})

    (event,) = _events(sim, target_id=app)
    assert event["initiator"]["host"]["address"] is None


def test_a_change_repeated_out_of_range_is_refused(sim: Sim) -> None:
    app = sim.id_of("server", "app-01")
    for extra in ({"repeat": 0}, {"repeat": 101}, {"status": 199}):
        body = {"target_id": app, "action": "stop", "detail": "", **extra}
        assert sim.client.post("/sim/changes", json=body).status_code == 422
    assert _events(sim) == []
