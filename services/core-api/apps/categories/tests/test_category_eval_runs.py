"""Category creation and eval/description-improvement runs."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Capability, User, UserRole
from apps.accounts.testing import grant_capability
from apps.audit.models import AuditLog
from apps.categories.models import Category, CategoryEvalRun, CategoryEvalStatus
from apps.categories.services.eval_runs import _ticket_cases, category_eval_runs
from apps.review.models import ReviewDecision, ReviewItem
from apps.teams.models import Department, Reassignment, TeamCategory
from apps.teams.testing import join
from apps.tickets.domain.masking import MaskResult
from apps.tickets.models import AiRun, Ticket
from infrastructure.dtos import (
    CategoryMetricsOut,
    CategoryOptimizeResponse,
    EvalMetricsOut,
    GenerateCategorySeedsResponse,
    OptimizeCandidateOut,
    OptimizeRoundOut,
    PIILevel,
    SeedReviewSummaryOut,
    SyntheticSeedOut,
)

JSON = "application/json"


@pytest.fixture(autouse=True)
def few_tickets_needed(settings):
    """Lets an evaluation run on a handful of tickets."""
    need_tickets(settings, target=0, others=0)


def need_tickets(settings, *, target: int, others: int, **more) -> None:
    tuning = settings.THRESHOLDS.tag_tuning.model_copy(
        update={"min_target_cases": target, "min_other_cases": others, **more}
    )
    settings.THRESHOLDS = settings.THRESHOLDS.model_copy(update={"tag_tuning": tuning})


def own(slug: str) -> None:
    TeamCategory.objects.create(team=Department.objects.get(slug="network"), category=slug)


def _person(username: str, role: UserRole) -> User:
    return User.objects.create_user(
        username=username, password="x", role=role.value, email=f"{username}@example.test"
    )


def _sample_metrics(
    *, target_slug: str, target_f1: float | None, stolen: int = 0
) -> EvalMetricsOut:
    per_cat = {
        "access": CategoryMetricsOut(
            precision=0.9, recall=0.9, f1=0.9, tp=9, fp=1, fn=1, support=10
        )
    }
    if target_f1 is not None:
        per_cat[target_slug] = CategoryMetricsOut(
            precision=target_f1,
            recall=target_f1,
            f1=target_f1,
            tp=8,
            fp=stolen,
            fn=1,
            support=9,
        )
    return EvalMetricsOut(
        target_f1=target_f1,
        min_f1=target_f1 if target_f1 is not None else 0.9,
        macro_f1=(0.9 + target_f1) / 2 if target_f1 is not None else 0.9,
        stolen_count=stolen,
        missed_count=1 if target_f1 is not None else 0,
        mean_truth_prob=0.88,
        above_threshold_rate=0.9,
        per_category=per_cat,
    )


# ── category creation ──


@pytest.mark.django_db
def test_manager_creates_category_in_shadow_mode(api_as):
    manager = _person("huy.pq", UserRole.MANAGER)
    res = api_as(manager).post(
        "/api/categories",
        json.dumps(
            {
                "slug": "kubernetes",
                "name": "Kubernetes",
                "description": "EKS clusters, pods, and Helm deployments.",
                "sort_order": 9,
                "reason": "Introduce dedicated K8s support queue",
            }
        ),
        content_type=JSON,
    )

    assert res.status_code == 201
    body = res.json()
    assert body["slug"] == "kubernetes"
    assert body["is_active"] is True
    assert body["is_routable"] is False
    assert body["is_security"] is False
    assert body["version"] == 1

    created = Category.objects.get(slug="kubernetes")
    assert created.is_active is True
    assert created.is_routable is False

    (audit,) = AuditLog.objects.filter(event="category_created")
    assert audit.payload["category"] == "kubernetes"
    assert audit.payload["reason"] == "Introduce dedicated K8s support queue"


@pytest.mark.django_db
def test_duplicate_slug_and_permissions_on_create(api_as):
    manager = _person("huy.pq", UserRole.MANAGER)
    dup = api_as(manager).post(
        "/api/categories",
        json.dumps(
            {
                "slug": "network",
                "name": "Net",
                "description": "Duplicate slug",
                "reason": "test",
            }
        ),
        content_type=JSON,
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "category_exists"

    # A technician granted WORKFLOW_ADMIN holds CATEGORIES_MANAGE, not CATEGORIES_DEFINE.
    tech = _person("khoa.lv", UserRole.TECHNICIAN)
    grant_capability(tech, Capability.WORKFLOW_ADMIN.value)
    forbidden = api_as(tech).post(
        "/api/categories",
        json.dumps(
            {
                "slug": "kubernetes",
                "name": "K8s",
                "description": "Clusters",
                "reason": "test",
            }
        ),
        content_type=JSON,
    )
    assert forbidden.status_code == 403


# ── eval & improve lifecycle ──


@pytest.mark.django_db
def test_eval_run_masks_seeds_executes_and_applies(
    api_as, monkeypatch, django_capture_on_commit_callbacks
):
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)

    # Create shadow-mode category.
    Category.objects.create(
        slug="kubernetes",
        name="Kubernetes",
        description="Kubernetes clusters and workloads.",
        is_active=True,
        is_routable=False,
        sort_order=9,
    )
    own("kubernetes")
    # Seed DB with safely-masked historical tickets.
    for i in range(4):
        Ticket.objects.create(
            public_id=f"TKT-CAT-ACC-{i}",
            reporter=reporter,
            subject_masked=f"Need IAM role {i}",
            body_masked="Please grant access.",
            pii_level="routine",
            category="access",
        )

    async def fake_mask(ticket_in, ner_max_share, taken=()):
        level = PIILevel.CRITICAL if "SECRET_PASSWORD" in ticket_in.body else PIILevel.ROUTINE
        return MaskResult(
            subject_masked=ticket_in.subject,
            body_masked=ticket_in.body.replace("alice@corp.test", "[EMAIL_1]"),
            pii_level=level,
            placeholder_map={},
        )

    scheduled: list[str] = []
    monkeypatch.setattr("apps.categories.services.eval_runs.mask", fake_mask)
    monkeypatch.setattr(
        "apps.categories.tasks.run_category_eval_task.delay",
        lambda run_id: scheduled.append(run_id),
    )

    # Critical PII in a seed example is refused before storage.
    bad_res = api_as(manager).post(
        "/api/categories/kubernetes/eval-runs",
        json.dumps(
            {
                "mode": "eval_and_improve",
                "seed_examples": [
                    {"subject": "Pod crash", "body": "Here is SECRET_PASSWORD"},
                ],
            }
        ),
        content_type=JSON,
    )
    assert bad_res.status_code == 422
    assert bad_res.json()["code"] == "insufficient_data"
    assert not scheduled

    # Valid seeds are masked and queued on commit.
    with django_capture_on_commit_callbacks(execute=True):
        start_res = api_as(manager).post(
            "/api/categories/kubernetes/eval-runs",
            json.dumps(
                {
                    "mode": "eval_and_improve",
                    "seed_examples": [
                        {
                            "subject": "EKS pod CrashLoopBackOff",
                            "body": "Contact alice@corp.test about pod OOMKilled",
                        },
                        {
                            "subject": "Helm release stuck",
                            "body": "Ingress rollout pending in namespace prod",
                        },
                        {
                            "subject": "EKS node group scaling",
                            "body": "Managed node group fails to join cluster",
                        },
                    ],
                }
            ),
            content_type=JSON,
        )
    assert start_res.status_code == 202
    run_id = start_res.json()["id"]
    assert scheduled == [run_id]

    stored_run = CategoryEvalRun.objects.get(id=run_id)
    assert "[EMAIL_1]" in stored_run.seed_examples_masked[0]["body_masked"]
    assert "alice@corp.test" not in stored_run.seed_examples_masked[0]["body_masked"]

    # Mock ai-engine optimize endpoint and execute the background task synchronously.
    captured_req = {}

    def fake_optimize(req):
        captured_req["req"] = req
        return CategoryOptimizeResponse(
            target_slug="kubernetes",
            mode="eval_and_improve",
            initial_description=req.initial_description,
            suggested_description="EKS clusters, pods, Helm releases, and Kubernetes nodes; NOT IAM permissions.",
            improved=True,
            baseline_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.72, stolen=1),
            suggested_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.95, stolen=0),
            rounds=[
                OptimizeRoundOut(
                    round_index=1,
                    candidates=[
                        OptimizeCandidateOut(
                            round_index=1,
                            candidate_index=1,
                            diagnosis="Added EKS/Helm scope and access boundary.",
                            description="EKS clusters, pods, Helm releases, and Kubernetes nodes; NOT IAM permissions.",
                            accepted=True,
                            val_score=0.92,
                            val_metrics=_sample_metrics(
                                target_slug="kubernetes", target_f1=0.95, stolen=0
                            ),
                        )
                    ],
                    best_val_score=0.92,
                )
            ],
            jev_calls=24,
            llm_calls=2,
            cost_usd=0.004,
        )

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        fake_optimize,
    )
    executed = category_eval_runs.execute_run(run_id)
    assert executed.status == CategoryEvalStatus.COMPLETED.value
    assert executed.improved is True
    assert captured_req["req"].target_slug == "kubernetes"

    # Technician can inspect the run, but cannot apply it.
    tech = _person("khoa.lv", UserRole.TECHNICIAN)
    list_res = api_as(tech).get("/api/categories/kubernetes/eval-runs")
    assert list_res.status_code == 200
    assert list_res.json()[0]["id"] == run_id

    get_res = api_as(tech).get(f"/api/categories/kubernetes/eval-runs/{run_id}")
    assert get_res.status_code == 200
    assert get_res.json()["suggested_metrics"]["target_f1"] == 0.95

    tech_apply = api_as(tech).post(
        f"/api/categories/kubernetes/eval-runs/{run_id}/apply",
        json.dumps({"use_suggested": True, "enable_routing": True, "reason": "promote"}),
        content_type=JSON,
    )
    assert tech_apply.status_code == 403

    # Manager applies suggested description and promotes category to routable.
    apply_res = api_as(manager).post(
        f"/api/categories/kubernetes/eval-runs/{run_id}/apply",
        json.dumps(
            {
                "use_suggested": True,
                "enable_routing": True,
                "reason": "Verified F1=0.95 on seed + DB regression set",
            }
        ),
        content_type=JSON,
    )
    assert apply_res.status_code == 200
    applied_cat = apply_res.json()
    assert applied_cat["is_routable"] is True
    assert (
        applied_cat["description"]
        == "EKS clusters, pods, Helm releases, and Kubernetes nodes; NOT IAM permissions."
    )
    assert applied_cat["version"] == 2

    refreshed_run = CategoryEvalRun.objects.get(id=run_id)
    assert refreshed_run.status == CategoryEvalStatus.APPLIED.value
    assert refreshed_run.applied_by_id == manager.id
    assert AuditLog.objects.filter(event="category_changed").exists()
    assert AuditLog.objects.filter(event="category_eval_applied").exists()


@pytest.mark.django_db
def test_eval_run_supports_regression_only_with_zero_seeds(
    api_as, monkeypatch, django_capture_on_commit_callbacks
):
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    Category.objects.create(
        slug="kubernetes",
        name="Kubernetes",
        description="EKS clusters and workloads.",
        is_active=True,
        is_routable=False,
        sort_order=9,
    )
    for i in range(3):
        Ticket.objects.create(
            public_id=f"TKT-REG-{i}",
            reporter=reporter,
            subject_masked=f"VPC timeout {i}",
            body_masked="Cannot reach RDS.",
            pii_level="routine",
            category="network",
        )

    monkeypatch.setattr(
        "apps.categories.tasks.run_category_eval_task.delay",
        lambda run_id: None,
    )
    with django_capture_on_commit_callbacks(execute=True):
        res = api_as(manager).post(
            "/api/categories/kubernetes/eval-runs",
            json.dumps({"mode": "eval_and_improve", "seed_examples": []}),
            content_type=JSON,
        )
    assert res.status_code == 202
    run_id = res.json()["id"]

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        lambda req: CategoryOptimizeResponse(
            target_slug="kubernetes",
            mode="regression_only",
            initial_description=req.initial_description,
            suggested_description=req.initial_description,
            improved=False,
            baseline_metrics=_sample_metrics(target_slug="kubernetes", target_f1=None, stolen=0),
            suggested_metrics=_sample_metrics(target_slug="kubernetes", target_f1=None, stolen=0),
            rounds=[],
            jev_calls=6,
            llm_calls=0,
            cost_usd=0.0,
        ),
    )
    executed = category_eval_runs.execute_run(run_id)
    assert executed.status == CategoryEvalStatus.COMPLETED.value
    assert executed.effective_mode == "regression_only"
    assert executed.improved is False


# ── synthetic seeds & review drift auto-fix ──


@pytest.mark.django_db
def test_generate_seeds_endpoint_and_auto_generate_in_run(
    api_as, monkeypatch, settings, django_capture_on_commit_callbacks
):
    manager = _person("huy.pq", UserRole.MANAGER)
    tech = _person("khoa.lv", UserRole.TECHNICIAN)
    Category.objects.create(
        slug="kubernetes",
        name="Kubernetes",
        description="EKS clusters, pods, and Helm charts.",
        is_active=True,
        is_routable=False,
        sort_order=9,
    )

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.generate_category_seeds",
        lambda req: GenerateCategorySeedsResponse(
            examples=[
                SyntheticSeedOut(
                    subject="Pod OOMKilled",
                    body="Pod restarting",
                    difficulty="clear",
                    review_status="passed",
                    review_note="Clear K8s issue.",
                ),
                SyntheticSeedOut(
                    subject="Ingress 502",
                    body="ALB target unhealthy",
                    difficulty="borderline",
                    review_status="auto_fixed",
                    review_note="Clarified K8s Ingress controller.",
                ),
                SyntheticSeedOut(
                    subject="Helm stuck",
                    body="Upgrade pending",
                    difficulty="clear",
                    review_status="passed",
                ),
            ],
            review_summary=SeedReviewSummaryOut(
                total_generated=4,
                passed_first_try=2,
                auto_fixed=1,
                rejected_and_replaced=1,
                review_rounds=2,
            ),
            llm_calls=4,
            cost_usd=0.005,
        ),
    )

    forbidden = api_as(tech).post(
        "/api/categories/kubernetes/eval-runs/generate-seeds",
        json.dumps({"count": 3}),
        content_type=JSON,
    )
    assert forbidden.status_code == 403

    res = api_as(manager).post(
        "/api/categories/kubernetes/eval-runs/generate-seeds",
        json.dumps({"count": 3, "max_review_rounds": 2}),
        content_type=JSON,
    )
    assert res.status_code == 200
    body = res.json()
    assert len(body["examples"]) == 3
    assert body["examples"][0]["subject"] == "Pod OOMKilled"
    assert body["examples"][1]["review_status"] == "auto_fixed"
    assert body["review_summary"]["rejected_and_replaced"] == 1

    # auto_generate_seeds=True fills a tag with too few tickets.
    need_tickets(settings, target=3, others=3)
    monkeypatch.setattr(
        "apps.categories.tasks.run_category_eval_task.delay",
        lambda run_id: None,
    )
    with django_capture_on_commit_callbacks(execute=True):
        start_res = api_as(manager).post(
            "/api/categories/kubernetes/eval-runs",
            json.dumps(
                {
                    "mode": "eval_and_improve",
                    "seed_examples": [],
                    "auto_generate_seeds": True,
                    "synthetic_seed_count": 3,
                }
            ),
            content_type=JSON,
        )
    assert start_res.status_code == 202
    run_id = start_res.json()["id"]

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        lambda req: CategoryOptimizeResponse(
            target_slug="kubernetes",
            mode="eval_and_improve",
            initial_description=req.initial_description,
            suggested_description="Refined K8s description.",
            improved=True,
            baseline_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.75, stolen=1),
            suggested_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.92, stolen=0),
            rounds=[],
            jev_calls=12,
            llm_calls=1,
            cost_usd=0.002,
        ),
    )
    executed = category_eval_runs.execute_run(run_id)
    assert executed.status == CategoryEvalStatus.COMPLETED.value
    assert executed.used_synthetic()
    assert executed.dataset_counts["seed_review_summary"]["passed_first_try"] == 2


@pytest.mark.django_db
def test_synthetic_only_dataset_ignores_db_tickets_and_generates_neighbor_seeds(
    api_as, monkeypatch, settings, django_capture_on_commit_callbacks
):
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    Category.objects.create(
        slug="kubernetes",
        name="Kubernetes",
        description="EKS clusters, pods, and Helm charts.",
        is_active=True,
        is_routable=False,
        sort_order=9,
    )
    need_tickets(settings, target=6, others=20)
    # Create noisy DB ticket that MUST NOT be included in synthetic_only mode.
    Ticket.objects.create(
        public_id="TKT-NOISY-DB",
        reporter=reporter,
        subject_masked="Noisy human-labeled ticket",
        body_masked="Should be excluded in synthetic_only.",
        pii_level="routine",
        category="access",
    )

    seed_requests: list[tuple[str, int]] = []

    def fake_gen_seeds(req):
        seed_requests.append((req.target_slug, req.count))
        return GenerateCategorySeedsResponse(
            examples=[
                SyntheticSeedOut(
                    subject=f"{req.target_slug} synth {i}",
                    body=f"Realistic {req.target_slug} ticket #{i}",
                    difficulty="clear",
                    review_status="passed",
                )
                for i in range(req.count)
            ],
            review_summary=SeedReviewSummaryOut(
                total_generated=req.count,
                passed_first_try=req.count,
                auto_fixed=0,
                rejected_and_replaced=0,
                review_rounds=1,
            ),
            llm_calls=2,
            cost_usd=0.002,
        )

    captured_opt = {}

    def fake_optimize(req):
        captured_opt["req"] = req
        return CategoryOptimizeResponse(
            target_slug="kubernetes",
            mode="eval_and_improve",
            initial_description=req.initial_description,
            suggested_description="EKS clusters, pods, Helm, and ingress.",
            improved=True,
            baseline_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.75, stolen=1),
            suggested_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.95, stolen=0),
            rounds=[],
            jev_calls=15,
            llm_calls=1,
            cost_usd=0.002,
        )

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.generate_category_seeds", fake_gen_seeds
    )
    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        fake_optimize,
    )
    monkeypatch.setattr("apps.categories.tasks.run_category_eval_task.delay", lambda rid: None)

    with django_capture_on_commit_callbacks(execute=True):
        start_res = api_as(manager).post(
            "/api/categories/kubernetes/eval-runs",
            json.dumps(
                {
                    "mode": "eval_and_improve",
                    "dataset_source": "synthetic_only",
                    "seed_examples": [],
                    "synthetic_seed_count": 6,
                }
            ),
            content_type=JSON,
        )
    assert start_res.status_code == 202
    run_id = start_res.json()["id"]

    executed = category_eval_runs.execute_run(run_id)
    assert executed.status == CategoryEvalStatus.COMPLETED.value
    assert executed.dataset_counts["dataset_source"] == "synthetic_only"
    assert ("kubernetes", 6) in seed_requests
    assert any(slug != "kubernetes" and cnt == 4 for slug, cnt in seed_requests)

    all_cases = [
        *captured_opt["req"].train_cases,
        *captured_opt["req"].val_cases,
        *captured_opt["req"].test_cases,
    ]
    assert all(c.id != "TKT-NOISY-DB" for c in all_cases)
    assert executed.llm_calls > 1


@pytest.mark.django_db
def test_review_drift_sweep_and_safe_auto_apply(
    api_as, monkeypatch, django_capture_on_commit_callbacks
):
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    reviewer = _person("khoa.lv", UserRole.TECHNICIAN)

    # Seed real DB tickets + 3 human review overrides predicting 'platform' instead of 'network'.
    for i in range(4):
        Ticket.objects.create(
            public_id=f"TKT-NET-{i}",
            reporter=reporter,
            subject_masked=f"VPC timeout {i}",
            body_masked="Cannot reach RDS in private subnet.",
            pii_level="routine",
            category="network",
        )
    for i in range(3):
        t = Ticket.objects.create(
            public_id=f"TKT-REV-{i}",
            reporter=reporter,
            subject_masked=f"Lambda VPC RDS timeout {i}",
            body_masked="Function times out connecting to RDS.",
            pii_level="routine",
            category="network",
        )
        ai_run = AiRun.objects.create(
            ticket=t,
            idempotency_key=f"rev-{i}",
            prompt_version="propose.v12",
            model="m",
            graph_version="v2.1",
            trust_signals={"classification": {"category_choice": "platform"}},
        )
        item = ReviewItem.objects.create(
            ticket=t, ai_run=ai_run, queue="low_confidence", state="decided"
        )
        ReviewDecision.objects.create(
            review_item=item,
            reviewer=reviewer,
            category_verdict="wrong",
            corrected_category="network",
            action_taken="reroute",
            override_reason="VPC reachability issue",
            time_spent_sec=10,
        )

    scheduled: list[str] = []
    monkeypatch.setattr(
        "apps.categories.tasks.run_category_eval_task.delay",
        lambda run_id: scheduled.append(run_id),
    )

    with django_capture_on_commit_callbacks(execute=True):
        sweep_res = api_as(manager).post(
            "/api/categories/review-drift-sweep",
            json.dumps({"window_days": 14, "min_overrides": 3}),
            content_type=JSON,
        )
    assert sweep_res.status_code == 200
    sweep_body = sweep_res.json()
    assert set(sweep_body["triggered_slugs"]) == {"network", "platform"}
    assert len(scheduled) == 2

    # Second sweep immediately hits 24h cooldown and skips both.
    second = api_as(manager).post(
        "/api/categories/review-drift-sweep",
        json.dumps({"window_days": 14, "min_overrides": 3}),
        content_type=JSON,
    )
    assert second.status_code == 200
    assert second.json()["triggered_slugs"] == []
    assert set(second.json()["skipped_slugs"]) == {"network", "platform"}

    net_run = CategoryEvalRun.objects.get(category__slug="network", trigger="review_loop")
    plat_run = CategoryEvalRun.objects.get(category__slug="platform", trigger="review_loop")
    assert net_run.auto_apply_if_safe is True

    # Safe improvement on 'network' auto-applies, bumps version, and audits category_auto_fixed.
    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        lambda req: CategoryOptimizeResponse(
            target_slug=req.target_slug,
            mode="eval_and_improve",
            initial_description=req.initial_description,
            suggested_description="Sharper network description including private-subnet Lambda timeouts.",
            improved=True,
            baseline_metrics=_sample_metrics(target_slug=req.target_slug, target_f1=0.80, stolen=1),
            suggested_metrics=_sample_metrics(
                target_slug=req.target_slug, target_f1=0.95, stolen=0
            ),
            rounds=[],
            jev_calls=20,
            llm_calls=1,
            cost_usd=0.002,
        ),
    )
    orig_version = Category.objects.get(slug="network").version
    done_net = category_eval_runs.execute_run(str(net_run.id))
    assert done_net.status == CategoryEvalStatus.APPLIED.value
    assert done_net.auto_applied is True
    assert "Auto-applied safely" in done_net.auto_apply_reason
    net_cat = Category.objects.get(slug="network")
    assert net_cat.version == orig_version + 1
    assert (
        net_cat.description
        == "Sharper network description including private-subnet Lambda timeouts."
    )
    assert AuditLog.objects.filter(event="category_auto_fixed").exists()

    # Unsafe improvement (min_f1 < 0.85) on 'platform' stays COMPLETED without overwriting.
    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description",
        lambda req: CategoryOptimizeResponse(
            target_slug=req.target_slug,
            mode="eval_and_improve",
            initial_description=req.initial_description,
            suggested_description="Risky platform description.",
            improved=True,
            baseline_metrics=_sample_metrics(target_slug=req.target_slug, target_f1=0.75, stolen=1),
            suggested_metrics=_sample_metrics(
                target_slug=req.target_slug, target_f1=0.80, stolen=0
            ),
            rounds=[],
            jev_calls=20,
            llm_calls=1,
            cost_usd=0.002,
        ),
    )
    plat_orig_desc = Category.objects.get(slug="platform").description
    done_plat = category_eval_runs.execute_run(str(plat_run.id))
    assert done_plat.status == CategoryEvalStatus.COMPLETED.value
    assert done_plat.auto_applied is False
    assert "min_f1" in done_plat.auto_apply_reason
    assert Category.objects.get(slug="platform").description == plat_orig_desc


@pytest.mark.django_db
def test_category_readiness_stages_and_high_trust_dataset(api_as, settings):
    need_tickets(settings, target=5, others=0)
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    reviewer = _person("khoa.lv", UserRole.TECHNICIAN)

    k8s = Category.objects.create(
        slug="kubernetes",
        name="Kubernetes",
        description="EKS clusters and pods.",
        is_active=True,
        is_routable=False,
        sort_order=9,
    )

    # Stage 1: < 5 real tickets -> day0_synthetic, recommends synthetic_only.
    res1 = api_as(manager).get("/api/categories/kubernetes/readiness")
    assert res1.status_code == 200
    assert res1.json()["stage"] == "day0_synthetic"
    assert res1.json()["recommended_dataset_source"] == "synthetic_only"
    assert res1.json()["is_routable"] is False

    # Add 4 resolved non-reassigned (Tier 1 high-trust) + 1 resolved reassigned (Tier 3) tickets.
    for i in range(4):
        Ticket.objects.create(
            public_id=f"TKT-HT-{i}",
            reporter=reporter,
            subject_masked=f"Pod crash {i}",
            body_masked="OOMKilled",
            pii_level="routine",
            status="resolved",
            category="kubernetes",
        )
    bounced = Ticket.objects.create(
        public_id="TKT-BOUNCED-1",
        reporter=reporter,
        subject_masked="Bounced ticket",
        body_masked="Originally misrouted",
        pii_level="routine",
        status="resolved",
        category="kubernetes",
    )
    Reassignment.objects.create(
        ticket=bounced,
        from_category="network",
        to_category="kubernetes",
        reason_code="wrong_category",
        note_masked="moved to k8s",
        actor=reviewer,
    )

    # Stage 2: >= 5 real tickets, no real eval passed yet -> shadow_validation, recommends hybrid.
    res2 = api_as(manager).get("/api/categories/kubernetes/readiness")
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["stage"] == "shadow_validation"
    assert body2["recommended_dataset_source"] == "hybrid"
    assert body2["total_real_tickets"] == 5
    assert body2["high_trust_ticket_count"] == 4
    assert body2["has_eval_passed"] is False

    # Verify _ticket_cases counts Tier 1 high-trust tickets and respects cap.
    run = CategoryEvalRun.objects.create(
        category=k8s,
        requested_by=manager,
        initial_description=k8s.description,
    )
    cases, counts = _ticket_cases(run, {"kubernetes"}, per_category_cap=4)
    assert counts["high_trust_real_tickets"] == 4
    assert counts["target_real_tickets"] == 4
    all_ids = {c.id for bucket in cases.values() for c in bucket}
    assert "TKT-BOUNCED-1" not in all_ids

    # Record a passing real-traffic eval run -> has_eval_passed becomes True.
    CategoryEvalRun.objects.create(
        category=k8s,
        requested_by=manager,
        status=CategoryEvalStatus.COMPLETED.value,
        initial_description=k8s.description,
        dataset_counts={"dataset_source": "hybrid", "synthetic_seeds": 0},
        baseline_metrics=_sample_metrics(target_slug="kubernetes", target_f1=0.92).model_dump(
            mode="json"
        ),
    )
    res3 = api_as(manager).get("/api/categories/kubernetes/readiness")
    assert res3.json()["has_eval_passed"] is True

    # Stage 3: promoted to routable -> live_monitored.
    k8s.is_routable = True
    k8s.save(update_fields=["is_routable"])
    res4 = api_as(manager).get("/api/categories/kubernetes/readiness")
    assert res4.json()["stage"] == "live_monitored"
    assert res4.json()["is_routable"] is True


@pytest.mark.django_db
def test_hybrid_dataset_excludes_tickets_created_before_target_category():
    manager = _person("huy.pq", UserRole.MANAGER)
    reporter = _person("lan.nt", UserRole.EMPLOYEE)

    old_ticket = Ticket.objects.create(
        public_id="TKT-OLD-PLAT-1",
        reporter=reporter,
        subject_masked="Orders database slow",
        body_masked="Created before database category existed",
        pii_level="routine",
        status="resolved",
        category="platform",
    )
    Ticket.objects.filter(pk=old_ticket.pk).update(created_at=timezone.now() - timedelta(days=7))

    db_cat = Category.objects.create(
        slug="database",
        name="Managed Databases",
        description="Managed databases, slow queries, backups.",
        is_active=True,
        is_routable=False,
        sort_order=10,
    )

    Ticket.objects.create(
        public_id="TKT-NEW-PLAT-1",
        reporter=reporter,
        subject_masked="Grafana dashboard timeout",
        body_masked="Created after database category existed",
        pii_level="routine",
        status="resolved",
        category="platform",
    )
    Ticket.objects.create(
        public_id="TKT-NEW-DB-1",
        reporter=reporter,
        subject_masked="Postgres connection pool exhausted",
        body_masked="Created after database category existed",
        pii_level="routine",
        status="resolved",
        category="database",
    )

    run = CategoryEvalRun.objects.create(
        category=db_cat,
        requested_by=manager,
        initial_description=db_cat.description,
    )
    cases, counts = _ticket_cases(run, {"platform", "database"})
    all_ids = {c.id for bucket in cases.values() for c in bucket}

    assert "TKT-OLD-PLAT-1" not in all_ids
    assert "TKT-NEW-PLAT-1" in all_ids
    assert "TKT-NEW-DB-1" in all_ids
    assert counts["cutoff_at"] == db_cat.created_at.isoformat()


@pytest.mark.django_db
def test_eval_run_samples_show_only_tickets_the_reader_may_read(api_as):
    """ADR-0068: a run's misclassified samples follow the reader's `tickets:read`."""
    network, compute = (Department.objects.get(slug=slug) for slug in ("network", "compute"))
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    tech = _person("khoa.lv", UserRole.TECHNICIAN)
    join(network, tech)
    manager = _person("huy.pq", UserRole.MANAGER)
    for public_id, team in (("TKT-EV-1", network), ("TKT-EV-2", compute)):
        Ticket.objects.create(
            public_id=public_id,
            reporter=reporter,
            subject_masked="s",
            body_masked="b",
            pii_level=PIILevel.ROUTINE.value,
            team=team,
            category="access",
        )
    sample = {"truth": "access", "predicted": "network", "confidence": 0.5, "subject_masked": "s"}
    metrics = _sample_metrics(target_slug="access", target_f1=0.9).model_dump(mode="json")
    metrics["sample_misclassifications"] = [
        {"id": i, **sample} for i in ("TKT-EV-1", "TKT-EV-2", "seed-1")
    ]
    category = Category.objects.get(slug="access")
    run = CategoryEvalRun.objects.create(
        category=category,
        initial_description="d",
        baseline_metrics=metrics,
        suggested_metrics=metrics,
        fixed=metrics["sample_misclassifications"],
        broken=metrics["sample_misclassifications"],
        rounds=[
            {
                "round_index": 0,
                "best_val_score": 0.9,
                "candidates": [
                    {
                        "round_index": 0,
                        "candidate_index": 0,
                        "diagnosis": "TKT-EV-2 reads like networking",
                        "description": "d",
                        "accepted": False,
                        "val_metrics": metrics,
                    }
                ],
            }
        ],
    )

    def diagnosis(user: User) -> str:
        out = api_as(user).get(f"/api/categories/access/eval-runs/{run.id}").json()
        return out["rounds"][0]["candidates"][0]["diagnosis"]

    assert diagnosis(tech) == ""
    assert diagnosis(manager) == ""

    def shown(user: User) -> list[list[str]]:
        client = api_as(user)
        one = client.get(f"/api/categories/access/eval-runs/{run.id}").json()
        (listed,) = client.get("/api/categories/access/eval-runs").json()
        return [
            [s["id"] for s in part["sample_misclassifications"]]
            for out in (one, listed)
            for part in (
                out["baseline_metrics"],
                out["suggested_metrics"],
                {"sample_misclassifications": out["fixed"]},
                {"sample_misclassifications": out["broken"]},
                out["rounds"][0]["candidates"][0]["val_metrics"],
            )
        ]

    assert shown(tech) == [["TKT-EV-1", "seed-1"]] * 10
    assert shown(manager) == [["TKT-EV-1", "TKT-EV-2", "seed-1"]] * 10

    Category.objects.filter(slug="access").update(is_private=True)
    assert shown(manager) == [["seed-1"]] * 10
    run.refresh_from_db()
    assert run.baseline_metrics == metrics


# ── tuning a description: the ticket floor, "improved", wording tests, going live ──


def _tickets(reporter: User, slug: str, count: int, prefix: str) -> list[Ticket]:
    return [
        Ticket.objects.create(
            public_id=f"TKT-{prefix}-{i}",
            reporter=reporter,
            subject_masked=f"{slug} {i}",
            body_masked="b",
            pii_level="routine",
            status="resolved",
            category=slug,
        )
        for i in range(count)
    ]


def _run(category: Category, **fields) -> CategoryEvalRun:
    return CategoryEvalRun.objects.create(
        category=category, initial_description=category.description, **fields
    )


@pytest.fixture
def platform() -> Category:
    """A tag created before every ticket of these tests."""
    Category.objects.filter(slug="platform").update(created_at=timezone.now() - timedelta(days=365))
    return Category.objects.get(slug="platform")


def _reply(req, *, improved: bool = False, **more) -> CategoryOptimizeResponse:
    metrics = _sample_metrics(target_slug=req.target_slug, target_f1=0.9)
    return CategoryOptimizeResponse(
        target_slug=req.target_slug,
        mode=req.mode,
        initial_description=req.initial_description,
        suggested_description=req.candidate_description or "Suggested.",
        improved=improved,
        baseline_metrics=metrics,
        suggested_metrics=metrics,
        **more,
    )


@pytest.mark.django_db
def test_a_run_with_too_few_tickets_stops_before_calling_ai_engine(settings, monkeypatch, platform):
    need_tickets(settings, target=3, others=0)
    _tickets(_person("lan.nt", UserRole.EMPLOYEE), "platform", 2, "FEW")
    monkeypatch.setattr("apps.categories.services.eval_runs.ai_engine", None)

    run = category_eval_runs.execute_run(str(_run(platform).id))

    assert run.status == CategoryEvalStatus.FAILED.value
    assert run.error_message.startswith("Too few test tickets: 2 of 3 with this tag")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "days, verdict, kept",
    [(0, None, False), (0, "correct", True), (0, "wrong", False), (30, None, True)],
)
def test_the_faulty_classifiers_tags_are_left_out_unless_a_person_confirmed_them(
    settings, platform, days, verdict, kept
):
    now = timezone.now()
    need_tickets(
        settings,
        target=0,
        others=0,
        faulty_tags_from=now - timedelta(days=5),
        faulty_tags_until=now + timedelta(days=5),
    )
    (ticket,) = _tickets(_person("lan.nt", UserRole.EMPLOYEE), "platform", 1, "DEC")
    ai_run = AiRun.objects.create(
        ticket=ticket,
        idempotency_key="k",
        prompt_version="p",
        model="m",
        graph_version="g",
        trust_signals={},
    )
    AiRun.objects.filter(pk=ai_run.pk).update(created_at=now - timedelta(days=days))
    if verdict:
        ReviewDecision.objects.create(
            review_item=ReviewItem.objects.create(
                ticket=ticket, ai_run=ai_run, queue="low_confidence", state="decided"
            ),
            reviewer=_person("khoa.lv", UserRole.TECHNICIAN),
            category_verdict=verdict,
            action_taken="approve",
            time_spent_sec=1,
        )

    cases, _ = _ticket_cases(_run(platform), {"platform"})

    assert [c.id for c in cases["platform"]] == ([ticket.public_id] if kept else [])


@pytest.mark.django_db
def test_a_suggestion_that_is_not_improved_cannot_be_applied(api_as, platform):
    run = _run(platform, status="completed", suggested_description="Other.", improved=False)

    response = api_as(_person("huy.pq", UserRole.MANAGER)).post(
        f"/api/tags/platform/eval-runs/{run.id}/apply",
        json.dumps({"reason": "surer"}),
        content_type=JSON,
    )

    assert (response.status_code, response.json()["code"]) == (409, "eval_not_improved")
    assert Category.objects.get(slug="platform").description == platform.description


@pytest.mark.django_db
def test_a_wording_test_changes_nothing_and_reuses_the_last_tickets(api_as, monkeypatch, platform):
    reporter = _person("lan.nt", UserRole.EMPLOYEE)
    manager = _person("huy.pq", UserRole.MANAGER)
    _tickets(reporter, "platform", 3, "ONE")
    _tickets(reporter, "billing", 3, "TWO")
    asked = []
    sample = {
        "id": "TKT-ONE-0",
        "subject_masked": "s",
        "truth": "platform",
        "predicted": "billing",
        "confidence": 0.9,
    }

    def score(req):
        asked.append(req)
        return _reply(req, improved=True, fixed=[sample])

    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.optimize_category_description", score
    )
    monkeypatch.setattr("apps.categories.tasks.run_category_eval_task.delay", lambda _: None)
    monkeypatch.setattr(
        "apps.categories.services.eval_runs.ai_engine.generate_category_seeds",
        lambda _: pytest.fail("enough tickets, none are made up"),
    )
    client = api_as(manager)

    def test_wording(text: str) -> dict:
        started = client.post(
            "/api/tags/platform/eval-runs",
            json.dumps({"mode": "test_wording", "wording": text}),
            content_type=JSON,
        )
        assert started.status_code == 202
        category_eval_runs.execute_run(started.json()["id"])
        return client.get(f"/api/tags/platform/eval-runs/{started.json()['id']}").json()

    first = test_wording("My wording.")
    _tickets(reporter, "platform", 3, "NEW")
    test_wording("My second wording.")

    assert [r.candidate_description for r in asked] == ["My wording.", "My second wording."]
    assert {c.id for c in asked[0].test_cases} == {c.id for c in asked[1].test_cases}
    assert [s["id"] for s in first["fixed"]] == ["TKT-ONE-0"]
    assert Category.objects.get(slug="platform").description == platform.description
    assert client.get("/api/tags/platform/eval-runs").json() == []
    assert client.get("/api/tags/platform/readiness").json()["has_eval_passed"] is False
    applied = client.post(
        f"/api/tags/platform/eval-runs/{first['id']}/apply",
        json.dumps({"reason": "mine"}),
        content_type=JSON,
    )
    assert applied.json()["code"] == "eval_not_improved"


@pytest.mark.django_db
def test_a_wording_test_needs_a_wording(api_as):
    response = api_as(_person("huy.pq", UserRole.MANAGER)).post(
        "/api/tags/platform/eval-runs",
        json.dumps({"mode": "test_wording", "wording": "  "}),
        content_type=JSON,
    )
    assert response.status_code == 422


@pytest.mark.django_db
def test_an_evaluation_that_passed_an_older_description_does_not_count(api_as, platform):
    passed = _sample_metrics(target_slug="platform", target_f1=0.95).model_dump(mode="json")
    client = api_as(_person("huy.pq", UserRole.MANAGER))
    Category.objects.filter(slug="platform").update(is_routable=False)
    _run(
        platform,
        status="completed",
        baseline_metrics=passed,
        dataset_counts={"dataset_source": "synthetic_only"},
    )
    ready = client.get("/api/tags/platform/readiness").json()
    assert (ready["stage"], ready["passed_on_synthetic"]) == ("ready", True)

    Category.objects.filter(slug="platform").update(description="Changed since.")
    assert client.get("/api/tags/platform/readiness").json()["has_eval_passed"] is False


@pytest.mark.django_db
def test_a_tag_without_an_owning_team_cannot_go_live(api_as):
    Category.objects.create(
        slug="kubernetes", name="Kubernetes", description="Clusters.", is_routable=False
    )
    client = api_as(_person("huy.pq", UserRole.MANAGER))

    def go_live():
        return client.patch(
            "/api/tags/kubernetes",
            json.dumps({"is_routable": True, "reason": "passed"}),
            content_type=JSON,
        )

    refused = go_live()
    assert (refused.status_code, refused.json()["code"]) == (409, "no_owning_team")
    own("kubernetes")
    assert go_live().json()["is_routable"] is True
