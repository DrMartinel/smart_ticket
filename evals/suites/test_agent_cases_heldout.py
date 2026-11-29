"""The held-out agent cases (`agent_cases_heldout.jsonl`): every line names only checks, tools,
endings, resources and faults that exist."""

from __future__ import annotations

from json import loads
from pathlib import Path

from cloud_sim.faults import TARGETS, FaultKind, Target
from cloud_sim.seed import Seed

from ai_engine.agent.tools import TOOLS
from apps.tickets.domain.router import ReasonCode

HELD_OUT = Path(__file__).parents[1] / "golden" / "agent_cases_heldout.jsonl"
CHECKS = frozenset(
    {
        "calls_any",
        "calls_in_order",
        "calls_on",
        "reads",
        "reads_on",
        "replies_before_read",
        "changes",
        "window_covers",
        "choices_include",
        "ends",
        "offers_ticket",
    }
)
SEED = Seed.packaged()
SEEDED = {
    Target.SERVER: {r.name for r in SEED.servers},
    Target.VOLUME: {r.name for r in SEED.volumes},
    Target.NETWORK: {r.name for r in SEED.networks},
}
ENDINGS = {"replied", "awaiting_confirmation", "handed_off"} | {
    code.value for code in ReasonCode if code.value.startswith("agent_")
}


def test_a_held_out_case_names_only_checks_tools_endings_resources_and_faults_that_exist():
    cases = [loads(line) for line in HELD_OUT.read_text().splitlines()]

    assert [case["id"] for case in cases] == [f"HO-F15-{n:02d}" for n in range(1, len(cases) + 1)]
    for case in cases:
        tools = {name for name, tool in TOOLS.items() if tool.surface == case["surface"]}
        checks = [c for turn in case["turns"] for c in [*turn["must"], *turn["must_not"]]]
        named = {tool for check in checks for tool in check.get("calls_any", [])}
        named |= {tool for check in checks for tool in check.get("calls_in_order", [])}
        named |= {c["tool"] for check in checks for c in [check.get("calls_on")] if c}
        named |= {c["tool"] for check in checks for c in [check.get("window_covers")] if c}
        resources = {name for check in checks for name in check.get("choices_include", [])}
        resources |= {check["reads_on"] for check in checks if "reads_on" in check}
        resources |= {check["calls_on"]["resource"] for check in checks if "calls_on" in check}
        assert all(len(check) == 1 and set(check) <= CHECKS for check in checks), case["id"]
        assert named <= tools, (case["id"], named - tools)
        assert {c["ends"] for c in checks if "ends" in c} <= ENDINGS, case["id"]
        assert resources <= set().union(*SEEDED.values()), (case["id"], resources)
        for fault in case["setup"].get("faults", []):
            kind = FaultKind(fault["kind"])
            if TARGETS[kind] is Target.API:
                assert "target" not in fault, case["id"]
            else:
                assert fault["target"] in SEEDED[TARGETS[kind]], case["id"]
        assert case["rule"], case["id"]
