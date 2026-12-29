"""POST /v1/classify-batch and POST /v1/optimize-category-description tests."""

from __future__ import annotations

import copy
import json

import pytest
from fastapi.testclient import TestClient

from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import JevChoice, LLMResult
from ai_engine.main import app


def _patch_client(monkeypatch, name: str, attr: str, fake) -> None:
    clone = copy.copy(getattr(clients, name))
    monkeypatch.setattr(clone, attr, fake)
    monkeypatch.setattr(clients, name, clone)


def _choose_from(ask_many):
    """A choice question answered with the category `ask_many` scores highest."""

    def choose(state, question_id, question):
        criteria = question["criteria"]
        scores = ask_many(state, {slug: {"criteria": c} for slug, c in criteria.items()})
        best = max(sorted(scores), key=lambda slug: scores[slug])
        return JevChoice(choice=best, confidence=scores[best], probabilities=scores)

    return choose


@pytest.fixture
def client():
    return TestClient(app)


def _base_categories() -> list[dict[str, str]]:
    return [
        {"slug": "access", "description": "IAM users, roles, SSO login, MFA."},
        {"slug": "security", "description": "Security issues."},
    ]


def _case(cid: str, subject: str, body: str, category: str) -> dict[str, str]:
    return {
        "id": cid,
        "subject_masked": subject,
        "body_masked": body,
        "category": category,
    }


def test_classify_batch_returns_ordered_results(client, monkeypatch):
    def fake_ask_many(state, questions):
        subj = state["ticket"]["subject"]
        if "GuardDuty" in subj:
            return {"access": 0.1, "security": 0.9}
        return {"access": 0.9, "security": 0.1}

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))

    resp = client.post(
        "/v1/classify-batch",
        json={
            "categories": _base_categories(),
            "items": [
                {"id": "t1", "subject_masked": "Grant IAM role", "body_masked": "Need access"},
                {"id": "t2", "subject_masked": "GuardDuty finding", "body_masked": "Crypto mining"},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["jev_calls"] == 2
    assert [(r["id"], r["category"]) for r in body["results"]] == [
        ("t1", "access"),
        ("t2", "security"),
    ]


def test_optimize_improves_description_and_skips_overlong(client, monkeypatch):
    def fake_ask_many(state, questions):
        sec_desc = questions["security"]["criteria"]["what"]
        subj = state["ticket"]["subject"]
        if "NOT access" in sec_desc:
            if "GuardDuty" in subj or "Leaked" in subj:
                return {"access": 0.1, "security": 0.9}
            return {"access": 0.9, "security": 0.1}
        # Initial naive description steals "Grant IAM" and misses "Leaked key".
        if "Grant IAM" in subj:
            return {"access": 0.9, "security": 0.9}
        if "Leaked" in subj:
            return {"access": 0.9, "security": 0.1}
        if "GuardDuty" in subj:
            return {"access": 0.1, "security": 0.9}
        return {"access": 0.9, "security": 0.1}

    replies = iter(
        [
            json.dumps({"diagnosis": "too long", "improved_description": "x" * 600}),  # > max 500
            json.dumps(
                {
                    "diagnosis": "Boundary with access was missing",
                    "improved_description": "GuardDuty findings and leaked keys; NOT access requests.",
                }
            ),
        ]
    )

    def fake_complete(*args, **kwargs):
        return LLMResult(
            text=next(replies), tokens_in=10, tokens_out=20, model="fake", cost_usd=0.01
        )

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))
    _patch_client(monkeypatch, "chat", "complete", fake_complete)

    train = [
        _case("a1", "Grant IAM role", "Need role", "access"),
        _case("a2", "SSO reset", "Locked out", "access"),
        _case("a3", "MFA device", "Lost phone", "access"),
        _case("s1", "GuardDuty alert", "Malware", "security"),
        _case("s2", "Leaked key", "Key on repo", "security"),
        _case("s3", "GuardDuty finding", "Port scan", "security"),
    ]
    val = [
        _case("va1", "Grant IAM policy", "Need admin", "access"),
        _case("va2", "SSO login", "Password", "access"),
        _case("va3", "MFA reset", "New device", "access"),
        _case("vs1", "GuardDuty crypto", "EC2 alert", "security"),
        _case("vs2", "Leaked secret", "Token leaked", "security"),
        _case("vs3", "GuardDuty API", "Suspicious call", "security"),
    ]
    test = [
        _case("ta1", "Grant IAM group", "Add user", "access"),
        _case("ta2", "SSO portal", "Cannot login", "access"),
        _case("ta3", "MFA token", "Sync issue", "access"),
        _case("ts1", "GuardDuty host", "Agent alert", "security"),
        _case("ts2", "Leaked access key", "Revoke key", "security"),
        _case("ts3", "GuardDuty S3", "Scan hit", "security"),
    ]

    resp = client.post(
        "/v1/optimize-category-description",
        json={
            "target_slug": "security",
            "initial_description": "Security issues.",
            "categories": _base_categories(),
            "train_cases": train,
            "val_cases": val,
            "test_cases": test,
            "min_confidence": 0.65,
            "min_tag_score": 0.65,
            "max_tags": 3,
            "mode": "eval_and_improve",
            "rounds": 1,
            "candidates_per_round": 2,
            "max_description_chars": 500,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "eval_and_improve"
    assert data["improved"] is True
    assert (
        data["suggested_description"] == "GuardDuty findings and leaked keys; NOT access requests."
    )
    assert data["baseline_metrics"]["target_f1"] < data["suggested_metrics"]["target_f1"]
    assert data["suggested_metrics"]["target_f1"] == 1.0
    assert (
        data["rounds"][0]["candidates"][0]["skipped_reason"]
        == "invalid or overlong (>500 chars) reply"
    )
    assert data["rounds"][0]["candidates"][1]["accepted"] is True
    assert data["llm_calls"] == 2


def test_optimize_regression_only_skips_llm_when_no_stolen_tickets(client, monkeypatch):
    def fake_ask_many(state, questions):
        return {slug: (0.95 if slug == "access" else 0.05) for slug in questions}

    llm_called = False

    def fake_complete(*args, **kwargs):
        nonlocal llm_called
        llm_called = True
        return LLMResult(text="{}", tokens_in=1, tokens_out=1, model="m", cost_usd=0.0)

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))
    _patch_client(monkeypatch, "chat", "complete", fake_complete)

    existing_only = [
        _case("a1", "Grant IAM", "Need role", "access"),
        _case("a2", "SSO login", "Cannot login", "access"),
        _case("a3", "MFA reset", "New phone", "access"),
    ]
    resp = client.post(
        "/v1/optimize-category-description",
        json={
            "target_slug": "billing",
            "initial_description": "Invoices and quota increases.",
            "categories": [
                {"slug": "access", "description": "IAM and SSO."},
                {"slug": "billing", "description": "Invoices and quota increases."},
            ],
            "train_cases": existing_only,
            "val_cases": existing_only,
            "test_cases": existing_only,
            "min_confidence": 0.65,
            "min_tag_score": 0.65,
            "max_tags": 3,
            "mode": "eval_and_improve",
            "rounds": 2,
            "candidates_per_round": 2,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "regression_only"
    assert data["improved"] is False
    assert data["baseline_metrics"]["target_f1"] is None
    assert data["baseline_metrics"]["stolen_count"] == 0
    assert data["llm_calls"] == 0
    assert llm_called is False


def test_optimize_regression_only_refines_when_stealing_existing_tickets(client, monkeypatch):
    def fake_ask_many(state, questions):
        bill_desc = questions["billing"]["criteria"]["what"]
        if "NOT IAM" in bill_desc:
            return {"access": 0.9, "billing": 0.1}
        return {"access": 0.9, "billing": 0.9}

    def fake_complete(*args, **kwargs):
        return LLMResult(
            text=json.dumps(
                {
                    "diagnosis": "Billing was stealing access tickets.",
                    "improved_description": "Invoices and quotas; NOT IAM or access requests.",
                }
            ),
            tokens_in=10,
            tokens_out=10,
            model="m",
            cost_usd=0.01,
        )

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))
    _patch_client(monkeypatch, "chat", "complete", fake_complete)

    existing_only = [
        _case("a1", "Grant IAM", "Need role", "access"),
        _case("a2", "SSO login", "Cannot login", "access"),
        _case("a3", "MFA reset", "New phone", "access"),
    ]
    resp = client.post(
        "/v1/optimize-category-description",
        json={
            "target_slug": "billing",
            "initial_description": "Account and billing requests.",
            "categories": [
                {"slug": "access", "description": "IAM and SSO."},
                {"slug": "billing", "description": "Account and billing requests."},
            ],
            "train_cases": existing_only,
            "val_cases": existing_only,
            "test_cases": existing_only,
            "min_confidence": 0.65,
            "min_tag_score": 0.65,
            "max_tags": 3,
            "mode": "eval_and_improve",
            "rounds": 1,
            "candidates_per_round": 1,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "regression_only"
    assert data["improved"] is True
    assert data["baseline_metrics"]["stolen_count"] == 3
    assert data["baseline_metrics"]["border_overlap_count"] == 3
    assert data["baseline_metrics"]["border_overlap_pairs"] == {"access<->billing": 3}
    assert data["suggested_metrics"]["stolen_count"] == 0
    assert data["suggested_metrics"]["border_overlap_count"] == 0


def test_a_wrong_choice_lowers_f1_when_both_tags_fire(client, monkeypatch):
    _patch_client(
        monkeypatch, "jev", "ask_many", lambda state, questions: dict.fromkeys(questions, 0.9)
    )
    _patch_client(
        monkeypatch,
        "jev",
        "choose",
        lambda *_: JevChoice(choice="access", confidence=0.9, probabilities={}),
    )
    resp = client.post(
        "/v1/optimize-category-description",
        json={
            "target_slug": "security",
            "initial_description": "Security issues.",
            "categories": _base_categories(),
            "val_cases": [_case(f"s{i}", "GuardDuty", "Malware", "security") for i in range(3)],
            "mode": "eval_only",
            "min_confidence": 0.65,
            "min_tag_score": 0.65,
            "max_tags": 3,
        },
    )
    assert resp.status_code == 200
    metrics = resp.json()["baseline_metrics"]
    assert (metrics["target_f1"], metrics["min_f1"]) == (0.0, 0.0)
    assert metrics["missed_count"] == 3


def test_generate_category_seeds(client, monkeypatch):
    prompts_seen: list[str] = []

    def fake_complete(system_prompt, user_prompt, *, schema_name, schema, temperature=None):
        prompts_seen.append(schema_name)
        if schema_name == "category_seeds":
            if len([p for p in prompts_seen if p == "category_seeds"]) == 1:
                return LLMResult(
                    text=json.dumps(
                        {
                            "examples": [
                                {
                                    "subject": "EKS pod CrashLoopBackOff",
                                    "body": "Container keeps restarting with OOMKilled in prod.",
                                    "difficulty": "clear",
                                },
                                {
                                    "subject": "Kubernetes pod issue",
                                    "body": "Something is wrong with my pod.",
                                    "difficulty": "clear",
                                },
                                {
                                    "subject": "Grant IAM admin to user",
                                    "body": "Please give bob IAM access.",
                                    "difficulty": "borderline",
                                },
                            ]
                        }
                    ),
                    tokens_in=20,
                    tokens_out=40,
                    model="fake",
                    cost_usd=0.002,
                )
            # Replacement for the rejected IAM ticket
            return LLMResult(
                text=json.dumps(
                    {
                        "examples": [
                            {
                                "subject": "Helm chart upgrade stuck",
                                "body": "Release remains pending-upgrade after timeout.",
                                "difficulty": "clear",
                            }
                        ]
                    }
                ),
                tokens_in=10,
                tokens_out=20,
                model="fake",
                cost_usd=0.001,
            )

        assert schema_name == "category_seeds_review"
        rev_round = len([p for p in prompts_seen if p == "category_seeds_review"])
        if rev_round == 1:
            return LLMResult(
                text=json.dumps(
                    {
                        "reviews": [
                            {
                                "index": 0,
                                "verdict": "pass",
                                "expected_category": "kubernetes",
                                "issues": [],
                                "critique": "Clear K8s OOM issue.",
                            },
                            {
                                "index": 1,
                                "verdict": "fix",
                                "expected_category": "kubernetes",
                                "issues": ["too_vague"],
                                "critique": "Added concrete symptom and namespace.",
                                "fixed_subject": "Pod stuck in ImagePullBackOff in staging",
                                "fixed_body": "Deployment web-api fails pulling ECR tag v1.2 in staging.",
                            },
                            {
                                "index": 2,
                                "verdict": "reject",
                                "expected_category": "access",
                                "issues": ["wrong_category"],
                                "critique": "This is an IAM permission request, not kubernetes.",
                            },
                        ]
                    }
                ),
                tokens_in=20,
                tokens_out=40,
                model="fake",
                cost_usd=0.002,
            )

        # Round 2 verifies both the auto-fixed ticket and the replacement ticket.
        return LLMResult(
            text=json.dumps(
                {
                    "reviews": [
                        {
                            "index": 0,
                            "verdict": "pass",
                            "expected_category": "kubernetes",
                            "issues": [],
                            "critique": "Fixed ticket is now concrete.",
                        },
                        {
                            "index": 1,
                            "verdict": "pass",
                            "expected_category": "kubernetes",
                            "issues": [],
                            "critique": "Replacement Helm ticket is clear.",
                        },
                    ]
                }
            ),
            tokens_in=15,
            tokens_out=25,
            model="fake",
            cost_usd=0.001,
        )

    _patch_client(monkeypatch, "chat", "complete", fake_complete)

    resp = client.post(
        "/v1/generate-category-seeds",
        json={
            "target_slug": "kubernetes",
            "target_name": "Kubernetes",
            "target_description": "EKS clusters, pods, and Helm deployments.",
            "other_categories": _base_categories(),
            "count": 3,
            "max_review_rounds": 2,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["examples"]) == 3
    statuses = {ex["subject"]: ex["review_status"] for ex in body["examples"]}
    assert statuses["EKS pod CrashLoopBackOff"] == "passed"
    assert statuses["Pod stuck in ImagePullBackOff in staging"] == "auto_fixed"
    assert statuses["Helm chart upgrade stuck"] == "passed"
    assert "Grant IAM admin to user" not in statuses
    summary = body["review_summary"]
    assert summary["total_generated"] == 4
    assert summary["passed_first_try"] == 1
    assert summary["auto_fixed"] == 1
    assert summary["rejected_and_replaced"] == 1
    assert summary["review_rounds"] == 2
    assert body["llm_calls"] == 4


def _wording_request(**over) -> dict:
    return {
        "target_slug": "security",
        "initial_description": "Security issues.",
        "categories": _base_categories(),
        "val_cases": [
            _case("s1", "Leaked key", "Key on repo", "security"),
            _case("s2", "GuardDuty alert", "Malware", "security"),
            _case("a1", "Grant IAM role", "Need role", "access"),
        ],
        "mode": "test_wording",
        "candidate_description": "Leaked keys.",
        "min_confidence": 0.65,
        "min_tag_score": 0.65,
        "max_tags": 3,
        **over,
    }


def test_a_tested_wording_lists_the_tickets_it_fixes_and_breaks(client, monkeypatch):
    def fake_ask_many(state, questions):
        subject = state["ticket"]["subject"]
        tuned = questions["security"]["criteria"]["what"] == "Leaked keys."
        secure = "Leaked" in subject if tuned else "GuardDuty" in subject
        return {"access": 0.1, "security": 0.9} if secure else {"access": 0.9, "security": 0.1}

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))

    data = client.post("/v1/optimize-category-description", json=_wording_request()).json()

    assert data["mode"] == "test_wording"
    assert data["suggested_description"] == "Leaked keys."
    assert [s["id"] for s in data["fixed"]] == ["s1"]
    assert [(s["id"], s["predicted"]) for s in data["broken"]] == [("s2", "access")]
    assert data["improved"] is False
    assert data["llm_calls"] == 0


def test_a_wording_test_without_a_wording_is_refused(client):
    resp = client.post(
        "/v1/optimize-category-description", json=_wording_request(candidate_description=" ")
    )
    assert resp.status_code == 422


def test_higher_confidence_alone_is_not_improved(client, monkeypatch):
    def fake_ask_many(state, questions):
        surer = questions["security"]["criteria"]["what"] != "Security issues."
        return {"access": 0.8, "security": 0.5 if surer else 0.2}

    _patch_client(monkeypatch, "jev", "ask_many", fake_ask_many)
    _patch_client(monkeypatch, "jev", "choose", _choose_from(fake_ask_many))
    _patch_client(
        monkeypatch,
        "chat",
        "complete",
        lambda *a, **k: LLMResult(
            text=json.dumps({"diagnosis": "d", "improved_description": "Leaked keys."}),
            tokens_in=1,
            tokens_out=1,
            model="m",
            cost_usd=0.0,
        ),
    )
    data = client.post(
        "/v1/optimize-category-description",
        json=_wording_request(mode="eval_and_improve", rounds=1, candidates_per_round=1),
    ).json()

    assert data["rounds"][0]["candidates"][0]["accepted"] is True
    assert (
        data["suggested_metrics"]["mean_truth_prob"] > data["baseline_metrics"]["mean_truth_prob"]
    )
    assert data["improved"] is False
    assert (data["fixed"], data["broken"]) == ([], [])
