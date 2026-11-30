"""
End-to-end — spec §12.2 (`test_end_to_end`, branch accuracy). The one suite
that exercises the real decision path: live ai-engine for signals and the
proposal, then core-api's own `router.route()`, imported rather than
reimplemented. A ticket answered with a 5xx is a branch miss; a 4xx or an
unreachable ai-engine fails the run.

Branch accuracy is reported, not gated: `trust_model_v0.json` is an
uncalibrated placeholder and the golden set is synthetic (spec §14 P1→P2).
Cases whose expected branch the router no longer has (`auto_reply`,
`clarify`, ADR-0060) are counted apart and left out of the accuracy.
"""

from __future__ import annotations

import httpx

from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.router import Branch
from apps.tickets.services.pipeline import router, trust_signals
from infrastructure.dtos import EngineSignals, LLMProposalEnvelope

from suites.golden_utils import analyze, load_golden, record_metric, sample

BRANCHES = frozenset(b.value for b in Branch)


def test_branch_accuracy(ai_engine_client, categories):
    cases = sample(load_golden(), n=15)
    labeled = [c for c in cases if c["truth"].get("expected_branch") in BRANCHES]
    retired = [c["id"] for c in cases if c["truth"].get("expected_branch") not in BRANCHES | {None}]
    correct = 0
    mismatches = []
    # Tickets whose masking failed (NER down or erroring). They reach HITL
    # as in production; listed so an NER outage reads as one, not as a
    # model regression.
    mask_failed = []
    errors = []

    for case in labeled:
        expected_branch = case["truth"]["expected_branch"]
        try:
            result = analyze(ai_engine_client, case["subject"], case["body"], categories=categories)
        except httpx.HTTPStatusError as e:
            if e.response.status_code < 500:
                raise
            errors.append(case["id"])
            mismatches.append((case["id"], expected_branch, "<error>", "<error>"))
            continue
        pii_level = PIILevel(result["pii_level"])
        if pii_level is PIILevel.MASK_FAILED:
            mask_failed.append(case["id"])
        proposal_dict = result.get("proposal")
        proposal = LLMProposalEnvelope(root=proposal_dict) if proposal_dict is not None else None

        signals = trust_signals(
            EngineSignals(**result["signals"]), pii_level, agent_handoff_reason=None
        )
        decision = router.route(signals, proposal, categories)

        if decision.branch.value == expected_branch:
            correct += 1
        else:
            mismatches.append(
                (case["id"], expected_branch, decision.branch.value, decision.reason_code.value)
            )

    accuracy = correct / len(labeled) if labeled else None
    print(
        f"\nEnd-to-end: branch_accuracy={accuracy} n={len(labeled)} mismatches={mismatches} "
        f"retired_branch_cases={retired} mask_failed={mask_failed} errors={errors}"
    )
    if accuracy is not None:
        record_metric("branch_accuracy", accuracy, n=len(labeled), errors=len(errors))
