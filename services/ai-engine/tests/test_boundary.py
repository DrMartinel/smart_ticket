"""
ai-engine's layering: main.py → schemas.py → graph/ → core/.
`core` is infrastructure (settings, prompts, DB, model clients) and must not
reach up into the pipeline or the HTTP layer. `schemas` holds only the HTTP
bodies, built from the graph's own types (the ticket, the proposal, the
signals), so the graph never imports it: what the pipeline works in is its
own, and the HTTP layer wraps it (mirrored in core-api, ADR-0010). An
upward import is how a "foundation" quietly starts depending on the graph,
and then can't be reused or tested without it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import ai_engine

_SRC = Path(ai_engine.__file__).parent

# Package (or module) -> the ai_engine modules it must never import.
_FORBIDDEN = {
    "core": ("ai_engine.graph", "ai_engine.schemas", "ai_engine.main"),
    "schemas.py": ("ai_engine.main", "ai_engine.core"),
    "graph": ("ai_engine.main", "ai_engine.schemas"),
    "agent": ("ai_engine.main", "ai_engine.schemas"),
}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def _files(part: str) -> list[Path]:
    target = _SRC / part
    return [target] if target.is_file() else sorted(target.rglob("*.py"))


@pytest.mark.parametrize("part", _FORBIDDEN, ids=list(_FORBIDDEN))
def test_no_upward_imports(part):
    bad = [
        f"{path.relative_to(_SRC)} imports {module}"
        for path in _files(part)
        for module in _imports(path)
        if module.startswith(_FORBIDDEN[part])
    ]
    assert bad == []


# The only modules that may read a ticket's earlier turns (ADR-0034, BR-F3-03).
_PRIOR_TURN_READERS = {
    "graph/ticket.py",
    "graph/nodes/draft_answer/node.py",
    "graph/nodes/infer/node.py",
}


# The agent's own memory of its conversation (BR-F15-17): the wire, its
# state, and the one prompt that reads it.
_AGENT_MEMORY_READERS = {
    "schemas.py",
    "graph/agent_state.py",
    "graph/nodes/agent/choose.py",
    # The guard reads the last card's items (ADR-0054 R1, R2).
    "graph/nodes/agent/check.py",
}


def test_only_the_draft_the_proposal_and_the_agent_read_earlier_turns():
    """Only the draft, the proposal, the agent's choose_action and its guard read earlier turns."""
    readers = {
        str(path.relative_to(_SRC))
        for path in _SRC.rglob("*.py")
        if "prior_turns" in path.read_text() or "earlier_turns" in path.read_text()
    }
    assert readers == _PRIOR_TURN_READERS | _AGENT_MEMORY_READERS
