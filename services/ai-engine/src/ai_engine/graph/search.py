"""
The knowledge-base search graph (ADR-0053): the triage graph's own screen and
retrieval nodes, from the injection screen to Jev's rerank, with nothing after
it. `main.py` invokes `search_graph` for `/v1/kb/search`.
"""

from __future__ import annotations

from ai_engine.graph.build.builder import GraphBuilder
from ai_engine.graph.build.node import SingleExit
from ai_engine.graph.nodes.candidate_pool.node import candidate_pool
from ai_engine.graph.nodes.draft_answer.node import draft_answer
from ai_engine.graph.nodes.injection import InjectionOutcome, injection
from ai_engine.graph.nodes.mask_guard import MaskGuardOutcome, mask_guard
from ai_engine.graph.nodes.rerank.node import rerank
from ai_engine.graph.nodes.retrieve.node import hybrid_retrieve
from ai_engine.graph.state import TriageState

_search = GraphBuilder(entry=injection)

_search.route(injection, InjectionOutcome.INJECTION_DETECTED, _search.end)
_search.route(injection, InjectionOutcome.INJECTION_CLEAR, mask_guard)
_search.route(mask_guard, MaskGuardOutcome.MASK_FAILED, _search.end)
_search.route(mask_guard, MaskGuardOutcome.MASKED, draft_answer)
_search.route(draft_answer, SingleExit.DONE, hybrid_retrieve)
_search.route(hybrid_retrieve, SingleExit.DONE, candidate_pool)
_search.route(candidate_pool, SingleExit.DONE, rerank)
_search.route(rerank, SingleExit.DONE, _search.end)
search_graph = _search.compile(TriageState)
