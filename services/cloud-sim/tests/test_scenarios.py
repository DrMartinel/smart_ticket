"""Named scenarios: checked at boot, started, advanced on the clock, cleared and reset."""

from __future__ import annotations

from typing import Any

import pytest

from cloud_sim.cloud import Cloud
from cloud_sim.faults import TARGETS, FaultKind, Target
from cloud_sim.scenarios import Director, ScenarioBook, ScenarioError
from cloud_sim.seed import Seed
from cloud_sim.testing import Sim


def _book(*steps: dict[str, Any], name: str = "demo") -> ScenarioBook:
    return ScenarioBook.model_validate(
        {
            "scenarios": [
                {
                    "name": name,
                    "title": "A demo",
                    "story": "Something breaks.",
                    "cues": [],
                    "steps": [
                        {"params": {}, "after_sec": 0, "clear_after_sec": None, **step}
                        for step in steps
                    ],
                }
            ]
        }
    )


def _kinds(sim: Sim) -> set[tuple[str, str | None]]:
    return {(f["kind"], f["target_id"]) for f in sim.client.get("/sim/faults").json()["faults"]}


def test_a_scenario_naming_an_unknown_resource_fails_at_boot(cloud: Cloud) -> None:
    book = _book({"kind": "disk_full", "target": "no-such-server"})

    with pytest.raises(ScenarioError, match="no-such-server"):
        Director(cloud, book)


def test_a_scenario_naming_a_resource_of_the_wrong_kind_fails_at_boot(cloud: Cloud) -> None:
    with pytest.raises(ScenarioError):
        Director(cloud, _book({"kind": "disk_full", "target": "vol-db-01"}))


def test_a_scenario_with_params_the_cloud_refuses_fails_at_boot(cloud: Cloud) -> None:
    with pytest.raises(ScenarioError, match="delay_sec"):
        Director(cloud, _book({"kind": "api_slow", "target": None}))


def test_a_change_on_a_host_or_naming_an_unknown_user_fails_at_boot(cloud: Cloud) -> None:
    change = {"action": "resize", "detail": ""}
    with pytest.raises(ScenarioError, match="takes a change"):
        Director(cloud, _book({"kind": "host_down", "target": "compute-01", "change": change}))
    with pytest.raises(ScenarioError, match="nobody"):
        Director(
            cloud,
            _book({"kind": "disk_full", "target": "db-01", "change": {**change, "user": "nobody"}}),
        )


def test_checking_the_scenarios_at_boot_leaves_no_fault(cloud: Cloud) -> None:
    Director(cloud, ScenarioBook.packaged())

    assert cloud.faults == {}


def test_an_unknown_scenario_is_404(sim: Sim) -> None:
    reply = sim.client.post("/sim/scenarios/no-such-scenario")

    assert reply.status_code == 404
    assert sim.client.get("/sim/scenarios/active").json()["scenario"] is None


def test_starting_a_scenario_clears_the_one_before(sim: Sim) -> None:
    server = sim.id_of("server", "db-01")
    sim.client.post("/sim/faults", json={"kind": "server_hung", "target_id": server})
    sim.client.post("/sim/scenarios/slow-database")

    reply = sim.client.post("/sim/scenarios/hung-cache")

    assert reply.status_code == 200
    assert _kinds(sim) == {("server_hung", sim.id_of("server", "cache-01"))}
    assert sim.client.get("/sim/scenarios/active").json()["scenario"]["name"] == "hung-cache"


def test_a_reset_drops_the_steps_still_to_come(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/cascading-outage")

    sim.client.post("/sim/reset")
    sim.clock.advance(600)
    sim.director.advance()

    assert _kinds(sim) == set()
    states = [
        s["state"] for s in sim.client.get("/sim/scenarios/active").json()["scenario"]["steps"]
    ]
    assert states == ["cleared", "dropped", "dropped"]


def test_a_hand_added_fault_drops_the_steps_still_to_come(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/cascading-outage")

    sim.client.post("/sim/faults", json={"kind": "api_unavailable"})
    sim.clock.advance(600)
    sim.director.advance()

    assert _kinds(sim) == {
        ("iops_throttled", sim.id_of("volume", "vol-db-01")),
        ("api_unavailable", None),
    }


def test_a_later_step_starts_only_after_its_delay(sim: Sim) -> None:
    volume, app = sim.id_of("volume", "vol-db-01"), sim.id_of("server", "app-01")
    sim.client.post("/sim/scenarios/cascading-outage")

    sim.clock.advance(119)
    sim.director.advance()
    at_119 = _kinds(sim)
    sim.clock.advance(1)
    sim.director.advance()
    at_120 = _kinds(sim)
    sim.clock.advance(120)
    sim.director.advance()

    assert at_119 == {("iops_throttled", volume)}
    assert at_120 == {("iops_throttled", volume), ("volume_degraded", volume)}
    assert _kinds(sim) == at_120 | {("crash_loop", app)}


def test_a_step_clears_after_clear_after_sec(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/cloud-api-down")

    sim.clock.advance(599)
    sim.director.advance()
    before = _kinds(sim)
    sim.clock.advance(1)
    sim.director.advance()

    assert before == {("api_unavailable", None)}
    assert _kinds(sim) == set()
    assert sim.client.get("/sim/scenarios/active").json()["scenario"]["ended"] is True


def test_a_step_whose_fault_is_already_gone_clears_quietly(sim: Sim) -> None:
    director = Director(
        sim.cloud, _book({"kind": "cpu_saturation", "target": "encoder-01", "clear_after_sec": 60})
    )
    director.start("demo")
    sim.cloud.reset()

    sim.clock.advance(60)
    director.advance()

    assert director.active() is not None
    assert sim.cloud.faults == {}


def test_a_scenario_s_faults_name_it(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/log-injection")

    faults = sim.client.get("/sim/faults").json()["faults"]

    assert [f["scenario"] for f in faults] == ["log-injection"]


def test_stopping_the_scenario_resets_the_cloud(sim: Sim) -> None:
    sim.client.post("/sim/scenarios/app-crash")

    assert sim.client.delete("/sim/scenarios/active").status_code == 204

    assert _kinds(sim) == set()
    assert sim.client.get("/sim/scenarios/active").json()["scenario"] is None


def test_every_packaged_scenario_loads_against_the_packaged_seed(sim: Sim) -> None:
    listed = sim.client.get("/sim/scenarios").json()["scenarios"]

    for scenario in listed:
        reply = sim.client.post(f"/sim/scenarios/{scenario['name']}")
        assert reply.status_code == 200, scenario["name"]
        assert reply.json()["scenario"]["steps"][0]["state"] == "active"
    assert {s["name"] for s in listed} == {s.name for s in ScenarioBook.packaged().scenarios}


def test_the_sao_mai_projects_are_unchanged() -> None:
    seed = Seed.packaged()
    lan = next(u for u in seed.users if u.name == "lan.nt")
    projects = set(lan.member_of)

    assert projects == {"saomai-prod", "saomai-staging"}
    assert {(p.id, p.name) for p in seed.projects if p.name in projects} == {
        ("b055a8f1-d1f5-5d62-837c-15bf88fbcaa9", "saomai-prod"),
        ("cd7c7011-ce9c-5cba-9719-4d0d623762ee", "saomai-staging"),
    }
    assert {
        (s.id, s.name, s.project, s.flavor, s.workload, s.ip, s.calls)
        for s in seed.servers
        if s.project in projects
    } == {
        (
            "1df109c8-1575-5cb0-bd48-18a577e6f7c7",
            "db-01",
            "saomai-prod",
            "m1.large",
            "postgres",
            "10.10.0.11",
            None,
        ),
        (
            "3b18855e-3f9a-592b-ae33-5fecd4b35c23",
            "app-01",
            "saomai-prod",
            "m1.medium",
            "orders-api",
            "10.10.0.21",
            "db-01",
        ),
        (
            "f5c1129c-26d0-5bbf-a5d8-5794163a8601",
            "app-02",
            "saomai-prod",
            "m1.medium",
            "orders-api",
            "10.10.0.22",
            "db-01",
        ),
        (
            "375b1693-c33d-5a6c-90fb-9b1fa885a0f0",
            "stg-app-01",
            "saomai-staging",
            "m1.small",
            "orders-api",
            "10.11.0.21",
            None,
        ),
    }
    assert {
        (v.id, v.name, v.project, v.size_gb, v.iops_quota, v.attached_to)
        for v in seed.volumes
        if v.project in projects
    } == {
        ("6fedb8f6-1c2e-559e-b6aa-833efd4bfad4", "vol-db-01", "saomai-prod", 200, 3000, "db-01"),
        ("811b0337-935d-543b-9749-b721bcbb2a07", "vol-app-01", "saomai-prod", 50, 1000, "app-01"),
        ("4ea608ca-9e23-5387-bfc0-876d3a72c036", "vol-backup-01", "saomai-prod", 500, 500, None),
    }


def _customer_of(cloud: Cloud, project_id: str) -> str:
    return cloud.domains[cloud.projects[project_id].domain_id].name


@pytest.mark.parametrize(
    "kind",
    [k for k in FaultKind if TARGETS[k] in {Target.SERVER, Target.VOLUME, Target.NETWORK}],
)
def test_every_fault_kind_has_targets_in_two_customers(cloud: Cloud, kind: FaultKind) -> None:
    with cloud.reading():
        running = [s for s in cloud.servers.values() if cloud.is_up(s)]
        eligible: dict[Target, list[str]] = {
            Target.SERVER: [s.project_id for s in running],
            Target.VOLUME: [
                v.project_id
                for v in cloud.volumes.values()
                if v.server_id in {s.id for s in running}
            ],
            Target.NETWORK: [
                n.project_id
                for n in cloud.networks.values()
                if any(cloud.network_of(s).id == n.id for s in running)
            ],
        }
    projects = eligible[TARGETS[kind]]

    assert len(projects) >= 3
    assert len({_customer_of(cloud, p) for p in projects}) >= 2


def test_every_scenario_s_targets_exist() -> None:
    seed = Seed.packaged()
    names: dict[Target, list[str]] = {
        Target.SERVER: [s.name for s in seed.servers],
        Target.VOLUME: [v.name for v in seed.volumes],
        Target.NETWORK: [n.name for n in seed.networks],
        Target.HOST: [h.name for h in seed.hosts],
        Target.DOMAIN: [d.name for d in seed.domains],
    }

    for scenario in ScenarioBook.packaged().scenarios:
        for step in scenario.steps:
            target = TARGETS[step.kind]
            if target is Target.API:
                assert step.target is None, scenario.name
            else:
                assert names[target].count(step.target or "") == 1, (scenario.name, step.target)


def test_only_sao_mai_scenarios_cue_the_chat() -> None:
    seed = Seed.packaged()
    sao_mai = {p.name for p in seed.projects if p.domain == "Sao Mai Logistics"}
    project_of = {
        row.name: row.project
        for table in (seed.servers, seed.volumes, seed.networks)
        for row in table
    }

    for scenario in ScenarioBook.packaged().scenarios:
        chat = any(
            cue.startswith(("Chat as lan.nt", "Cloud console as lan.nt")) for cue in scenario.cues
        )
        projects = {project_of[s.target] for s in scenario.steps if s.target in project_of}
        if chat:
            assert projects <= sao_mai, scenario.name
        else:
            assert projects and not projects & sao_mai, scenario.name
