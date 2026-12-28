"""
Base Django settings. Environment-specific overrides live in development.py,
production.py and test.py.

Everything that varies between environments is read through `env()`: from
the repo root's `.env` (git-ignored; start from `cp .env.example .env`, the
template that documents each setting) or a real environment variable, which
wins. Never from a default in this file, and never from the template itself.
The template's values are dev-only: production.py refuses its secrets.
"""

import os
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

import yaml
from corsheaders.defaults import default_headers as default_cors_headers
from django.core.exceptions import ImproperlyConfigured
from celery.schedules import crontab
from dotenv import dotenv_values
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# ── Environment ─────────────────────────────────────────────────────────
# The repo root (the image's /workspace). Containers have no .env there
# (.dockerignore): compose hands them its contents as environment variables.
REPO_ROOT = BASE_DIR.parent.parent
ENV_FILE = REPO_ROOT / ".env"


def layered_env(*sources: Mapping[str, str | None]) -> dict[str, str]:
    """Later sources win. Empty counts as unset: a blank line in .env is a
    setting nobody filled in, not a value."""
    return {key: value for source in sources for key, value in source.items() if value}


_ENV = layered_env(dotenv_values(ENV_FILE), os.environ)


def env(key: str) -> str:
    """A setting with no value anywhere fails the boot: there is no
    fallback to a number nobody chose."""
    try:
        return _ENV[key]
    except KeyError:
        raise ImproperlyConfigured(
            f"{key} is not set: add it to {ENV_FILE} (see .env.example) or the environment"
        )


def env_bool(key: str) -> bool:
    return env(key).lower() == "true"


def env_path(key: str) -> str:
    """Relative to the repo root, so it works from any cwd; an absolute
    path is kept as is."""
    return str((REPO_ROOT / env(key)).resolve())


SECRET_KEY = env("SECRET_KEY")
DEBUG = env_bool("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS").split(",")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "corsheaders",
    "ninja_extra",
    "apps.core",
    "apps.dbextras",
    "apps.accounts",
    "apps.audit",
    "apps.tickets",
    "apps.kb",
    "apps.review",
    "apps.fewshot",
    "apps.itsm_mock",
    "apps.metrics",
    "apps.chat",
    "apps.lifecycle",
    "apps.categories",
    "apps.teams",
    "apps.notifications",
    "apps.sla",
    "apps.requester",
    "apps.security",
    "apps.rollout",
    "apps.incidents",
    "apps.reports",
    "apps.agent",
    "apps.infra",
    "apps.plans",
    "apps.events",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.core.middleware.TraceIdMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES: list[dict[str, Any]] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_USER_MODEL = "accounts.User"

# ── Database ─────────────────────────────────────────────────────────────
# DATABASE_URL, e.g. postgresql://app_user:app_password@db:5432/smart_triage
_db_url = env("DATABASE_URL")


def _parse_database_url(url: str) -> dict[str, Any]:
    # Minimal parser to avoid an extra dependency (dj-database-url) for a
    # single, well-known URL shape.
    from urllib.parse import urlparse

    p = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": p.path.lstrip("/"),
        "USER": p.username,
        "PASSWORD": p.password,
        "HOST": p.hostname,
        "PORT": p.port or 5432,
    }


DATABASES = {"default": _parse_database_url(_db_url)}
# Only for Django's own auto-created tables (the user-to-group link table).
# Every model of ours declares a UUID primary key instead (ADR-0011), and
# apps/dbextras/tests/test_primary_keys.py fails if one forgets.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Apps whose rows a serialized-rollback test does not restore: audit_log is append-only.
TEST_NON_SERIALIZED_APPS = ["apps.audit"]

# ── Celery ───────────────────────────────────────────────────────────────
CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND")
CELERY_TASK_ACKS_LATE = True  # spec §10.3: worker death mid-task must not drop the ticket
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "expire-pii-quarantine": {
        "task": "apps.tickets.tasks.expire_pii_quarantine",
        "schedule": 3600.0,  # hourly
    },
    "expire-fewshot-examples": {
        "task": "apps.fewshot.tasks.expire_fewshot_examples",
        "schedule": 3600.0,
    },
    "weekly-drift-check": {
        "task": "apps.metrics.tasks.weekly_drift_check",
        "schedule": 604800.0,
    },
    "lifecycle-watchdog": {
        "task": "apps.lifecycle.tasks.watchdog",
        "schedule": float(env("LIFECYCLE_WATCHDOG_INTERVAL_SEC")),
    },
    "notifications-sweep": {
        "task": "apps.notifications.tasks.sweep",
        "schedule": float(env("NOTIFICATION_SWEEP_INTERVAL_SEC")),
    },
    "sla-sweep": {
        "task": "apps.sla.tasks.sweep",
        "schedule": float(env("SLA_SWEEP_INTERVAL_SEC")),
    },
    "requester-sweep": {
        "task": "apps.requester.tasks.sweep",
        "schedule": float(env("REQUESTER_SWEEP_INTERVAL_SEC")),
    },
    "security-sweep": {
        "task": "apps.security.tasks.sweep",
        "schedule": float(env("SECURITY_SWEEP_INTERVAL_SEC")),
    },
    "incidents-sweep": {
        "task": "apps.incidents.tasks.sweep",
        "schedule": float(env("INCIDENT_SWEEP_INTERVAL_SEC")),
    },
    "rollout-sweep": {
        "task": "apps.rollout.tasks.sweep",
        "schedule": float(env("ROLLOUT_SWEEP_INTERVAL_SEC")),
    },
    "access-sweep": {
        "task": "apps.accounts.tasks.access_sweep",
        "schedule": float(env("ACCESS_SWEEP_INTERVAL_SEC")),
    },
    "itsm-sweep": {
        "task": "apps.itsm_mock.tasks.sweep",
        "schedule": float(env("ITSM_SWEEP_INTERVAL_SEC")),
    },
    "sla-holiday-check": {
        "task": "apps.sla.tasks.holiday_check",
        # 07:00 Asia/Ho_Chi_Minh (UTC+7); CELERY_TIMEZONE is UTC.
        "schedule": crontab(minute=0, hour=0),
    },
    "kb-gaps-build": {
        "task": "apps.kb.tasks.gaps_build",
        # Monday 06:00 Asia/Ho_Chi_Minh (UTC+7) is Sunday 23:00 UTC; CELERY_TIMEZONE is UTC.
        "schedule": crontab(minute=0, hour=23, day_of_week=0),
    },
    "reports-build-facts": {
        "task": "apps.reports.tasks.build_facts",
        # REPORT_FACTS_BUILD_HOUR is Asia/Ho_Chi_Minh (UTC+7); CELERY_TIMEZONE is UTC.
        "schedule": crontab(minute=0, hour=(int(env("REPORT_FACTS_BUILD_HOUR")) - 7) % 24),
    },
    "reports-weekly-email": {
        "task": "apps.reports.tasks.weekly_email",
        # Monday 07:30 Asia/Ho_Chi_Minh (UTC+7) is Monday 00:30 UTC.
        "schedule": crontab(minute=30, hour=0, day_of_week=1),
    },
    "notifications-purge": {
        "task": "apps.notifications.tasks.purge",
        # 02:00 Asia/Ho_Chi_Minh (UTC+7); CELERY_TIMEZONE is UTC.
        "schedule": crontab(minute=0, hour=19),
    },
}

# ── CORS (web talks to core-api from a different origin in dev) ────────────
CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS").split(",")
# The refresh cookie travels on the frontends' credentialed requests (ADR-0029).
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = (*default_cors_headers, "x-auth-client", "x-agent-action")

# ── Sign-in sessions (ADR-0029); `.env.example` explains each value ──────
NINJA_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(seconds=int(env("AUTH_ACCESS_TOKEN_LIFETIME_SEC"))),
}
AUTH_REFRESH_IDLE_HOURS = int(env("AUTH_REFRESH_IDLE_HOURS"))
AUTH_SESSION_MAX_HOURS = int(env("AUTH_SESSION_MAX_HOURS"))
AUTH_REFRESH_REUSE_GRACE_SEC = int(env("AUTH_REFRESH_REUSE_GRACE_SEC"))
AUTH_COOKIE_SECURE = env_bool("AUTH_COOKIE_SECURE")
AUTH_COOKIE_SAMESITE = env("AUTH_COOKIE_SAMESITE")
if AUTH_COOKIE_SAMESITE not in ("Lax", "Strict", "None"):
    raise ImproperlyConfigured("AUTH_COOKIE_SAMESITE must be Lax, Strict or None")

# ── Sign-in through Keycloak (F13, ADR-0032); `.env.example` explains each value ──
OIDC_ISSUER_URL = env("OIDC_ISSUER_URL")
OIDC_SERVER_URL = env("OIDC_SERVER_URL")
OIDC_CLIENT_ID = env("OIDC_CLIENT_ID")
OIDC_CLIENT_SECRET = env("OIDC_CLIENT_SECRET")
OIDC_REDIRECT_URIS = env("OIDC_REDIRECT_URIS").split(",")
OIDC_JWKS_CACHE_SEC = int(env("OIDC_JWKS_CACHE_SEC"))
OIDC_MIN_REFETCH_SEC = float(env("OIDC_MIN_REFETCH_SEC"))
OIDC_CLOCK_SKEW_SEC = int(env("OIDC_CLOCK_SKEW_SEC"))
OIDC_HTTP_CONNECT_TIMEOUT_SEC = float(env("OIDC_HTTP_CONNECT_TIMEOUT_SEC"))
OIDC_HTTP_READ_TIMEOUT_SEC = float(env("OIDC_HTTP_READ_TIMEOUT_SEC"))
KEYCLOAK_ADMIN_CLIENT_ID = env("KEYCLOAK_ADMIN_CLIENT_ID")
KEYCLOAK_ADMIN_CLIENT_SECRET = env("KEYCLOAK_ADMIN_CLIENT_SECRET")
KEYCLOAK_RUNBOOK_CLIENT_ID = env("KEYCLOAK_RUNBOOK_CLIENT_ID")
KEYCLOAK_RUNBOOK_CLIENT_SECRET = env("KEYCLOAK_RUNBOOK_CLIENT_SECRET")

# ── Runbook executors (F12, ADR-0038); `.env.example` explains each value ──
ITSM_EXECUTOR_TIMEOUT_SEC = float(env("ITSM_EXECUTOR_TIMEOUT_SEC"))
ITSM_RUN_STUCK_SEC = int(env("ITSM_RUN_STUCK_SEC"))
ITSM_GRANTABLE_GROUP_PREFIXES = [
    p.strip() for p in env("ITSM_GRANTABLE_GROUP_PREFIXES").split(",") if p.strip()
]

# ── The cloud and its observability (F17, ADR-0048); `.env.example` explains each value ──
OPENSTACK_AUTH_URL = env("OPENSTACK_AUTH_URL")
OPENSTACK_SERVICE_DOMAIN = env("OPENSTACK_SERVICE_DOMAIN")
OPENSTACK_SERVICE_USER = env("OPENSTACK_SERVICE_USER")
OPENSTACK_SERVICE_PASSWORD = env("OPENSTACK_SERVICE_PASSWORD")
OPENSTACK_FEDERATION_IDP = env("OPENSTACK_FEDERATION_IDP")
OPENSTACK_FEDERATION_PROTOCOL = env("OPENSTACK_FEDERATION_PROTOCOL")
ALERTMANAGER_URL = env("ALERTMANAGER_URL")
INFRA_CONNECT_TIMEOUT_SEC = float(env("INFRA_CONNECT_TIMEOUT_SEC"))
INFRA_READ_TIMEOUT_SEC = float(env("INFRA_READ_TIMEOUT_SEC"))
INFRA_CUE_READ_TIMEOUT_SEC = float(env("INFRA_CUE_READ_TIMEOUT_SEC"))
INFRA_CUE_SOFT_TIME_LIMIT_SEC = int(env("INFRA_CUE_SOFT_TIME_LIMIT_SEC"))
PROMETHEUS_URL = env("PROMETHEUS_URL")
PROMETHEUS_PARSE_URL = env("PROMETHEUS_PARSE_URL")
ELASTICSEARCH_URL = env("ELASTICSEARCH_URL")
ELASTICSEARCH_USERNAME = env("ELASTICSEARCH_USERNAME")
ELASTICSEARCH_PASSWORD = env("ELASTICSEARCH_PASSWORD")
KIBANA_URL = env("KIBANA_URL")
PROMETHEUS_UI_URL = env("PROMETHEUS_UI_URL")

# ── Smart Triage domain settings ────────────────────────────────────────
# ai-engine is the only vLLM client (ADR-0012): core-api's embeddings and PII
# NER go through AI_ENGINE_URL, so core-api has no model URL, model name or
# embedding provider.
AI_ENGINE_URL = env("AI_ENGINE_URL")
# Read and connect timeouts for calls to ai-engine are separate on purpose;
# `.env.example` explains both values.
MODEL_TIMEOUT_SEC = float(env("MODEL_TIMEOUT_SEC"))
MODEL_CONNECT_TIMEOUT_SEC = float(env("MODEL_CONNECT_TIMEOUT_SEC"))
AI_ENGINE_ANALYZE_GRACE_SEC = float(env("AI_ENGINE_ANALYZE_GRACE_SEC"))
AI_ENGINE_AGENT_READ_TIMEOUT_SEC = float(env("AI_ENGINE_AGENT_READ_TIMEOUT_SEC"))
AGENT_SWEEP_INTERVAL_SEC = float(env("AGENT_SWEEP_INTERVAL_SEC"))
PII_ENCRYPTION_KEY = env("PII_ENCRYPTION_KEY")
PII_QUARANTINE_TTL_HOURS = int(env("PII_QUARANTINE_TTL_HOURS"))
AI_ENGINE_RO_PASSWORD = env("POSTGRES_AI_RO_PASSWORD")
DB_APP_ROLE = DATABASES["default"]["USER"]

# ── Ticket lifecycle (ADR-0028); `.env.example` explains each value ──────
LIFECYCLE_HTTP_CONNECT_TIMEOUT_SEC = float(env("LIFECYCLE_HTTP_CONNECT_TIMEOUT_SEC"))
LIFECYCLE_HTTP_READ_TIMEOUT_SEC = float(env("LIFECYCLE_HTTP_READ_TIMEOUT_SEC"))
LIFECYCLE_HTTP_TOTAL_TIMEOUT_SEC = float(env("LIFECYCLE_HTTP_TOTAL_TIMEOUT_SEC"))
LIFECYCLE_RULE_PATTERN_TIMEOUT_SEC = float(env("LIFECYCLE_RULE_PATTERN_TIMEOUT_SEC"))
LIFECYCLE_HTTP_MAX_RESPONSE_BYTES = int(env("LIFECYCLE_HTTP_MAX_RESPONSE_BYTES"))
LIFECYCLE_WEBHOOK_ALLOWED_HOSTS = [
    h.strip().lower() for h in env("LIFECYCLE_WEBHOOK_ALLOWED_HOSTS").split(",") if h.strip()
]
LIFECYCLE_PUBLIC_BASE_URL = env("LIFECYCLE_PUBLIC_BASE_URL")
LIFECYCLE_CALLBACK_WAIT_SEC = int(env("LIFECYCLE_CALLBACK_WAIT_SEC"))
LIFECYCLE_RUN_STUCK_SEC = int(env("LIFECYCLE_RUN_STUCK_SEC"))
LIFECYCLE_RETRY_BACKOFF_BASE_SEC = float(env("LIFECYCLE_RETRY_BACKOFF_BASE_SEC"))
LIFECYCLE_RETRY_BACKOFF_MAX_SEC = float(env("LIFECYCLE_RETRY_BACKOFF_MAX_SEC"))

EMAIL_BACKEND = env("EMAIL_BACKEND")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL")
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = int(env("EMAIL_PORT"))

# ── Notifications (F4, ADR-0033); `.env.example` explains each value ─────
NOTIFICATION_POLL_SEC = int(env("NOTIFICATION_POLL_SEC"))
NOTIFICATION_PUBLIC_BASE_URL = env("NOTIFICATION_PUBLIC_BASE_URL")
NOTIFICATION_CHAT_BASE_URL = env("NOTIFICATION_CHAT_BASE_URL")
NOTIFICATION_SECRET_KEY = env("NOTIFICATION_SECRET_KEY")


# The schema of thresholds.yaml (spec §8, §13). Parsed at boot, so a missing
# or malformed file stops core-api starting instead of surfacing mid-routing.


class RetrievalThresholds(BaseModel):
    # On Jev's scale, the final reranker on every run (ADR-0026).
    floor: float = Field(ge=0, le=1)
    # On Jev's rerank choice confidence: the agent's search shows no page below it.
    min_rerank_confidence: float = Field(ge=0, le=1)


class IncidentThresholds(BaseModel):
    similarity: float = Field(ge=0, le=1)
    window_minutes: int
    min_count: int
    sigma_multiplier: float
    # A confirmed incident's own target, 24×7 (F7, BR-F7-10).
    resolve_target_minutes: int = Field(ge=1)
    # Days after which a resolved incident closes itself.
    auto_close_after_days: int = Field(ge=1)


class FewshotThresholds(BaseModel):
    max_per_category: int
    ttl_days: int
    min_diversity: float
    require_user_confirmed: bool


class BudgetThresholds(BaseModel):
    max_latency_sec: int
    daily_cost_ceiling_usd: float


class AlertThresholds(BaseModel):
    reviewer_approve_rate_max: float
    reviewer_median_time_min_sec: int
    override_rate_delta_max: float


class ClassificationThresholds(BaseModel):
    # On Jev's choice confidence, the category's classifier (ADR-0017).
    min_confidence: float = Field(ge=0, le=1)
    # The extra tags beside that choice (ADR-0080).
    min_tag_score: float = Field(ge=0, le=1)
    max_tags: int = Field(ge=1, le=3)


class MaskingThresholds(BaseModel):
    # Above this share of a ticket's text, NER's spans (beyond the regex
    # hits) make the ticket MASK_FAILED instead of passing it on over-masked.
    ner_max_share: float = Field(gt=0, le=1)
    # The most texts, and characters, one NER call reads of the cloud's free text.
    batch_max_texts: int = Field(ge=1)
    batch_max_chars: int = Field(ge=1)


class LifecycleThresholds(BaseModel):
    # Moves and field writes one action may set off in a chain (ADR-0028).
    max_chain_depth: int = Field(ge=1)
    # Attempts at an action that fails transiently, then the run fails.
    action_max_attempts: int = Field(ge=1)
    # Minutes between the sweeps that raise ticket.idle for workflow idle timers.
    idle_sweep_minutes: int = Field(ge=1)


class EventsThresholds(BaseModel):
    # Days a domain_events row is kept before events.purge deletes it (F19 FR-F19-009).
    retention_days: int = Field(ge=1)
    # Retries on transient errors when dispatching after-commit event subscribers.
    dispatch_attempts: int = Field(ge=1)


class AccessDeniedThresholds(BaseModel):
    # One `access_denied` audit row per user, route and method in this window.
    audit_window_seconds: int = Field(ge=1)


class PiiRevealThresholds(BaseModel):
    # Reveals one person may make in an hour; the next is refused (F5, BR-F5-07).
    max_per_user_per_hour: int = Field(ge=1)
    # How long a revealed value stays on screen.
    display_seconds: int = Field(ge=1)


class IdentityThresholds(BaseModel):
    # Minutes between Keycloak syncs; a leaver's sessions end within one (K11).
    sync_interval_minutes: int = Field(ge=1)
    # Failed passwords before a break-glass account locks, and for how long.
    local_max_failures: int = Field(ge=1)
    local_failure_window_minutes: int = Field(ge=1)
    local_lockout_minutes: int = Field(ge=1)
    # Break-glass accounts allowed at once (BR-F13-06).
    max_break_glass_accounts: int = Field(ge=0)
    # Failed sync runs in a row before identity_sync_failed is audited.
    sync_failures_before_alert: int = Field(ge=1)


class NotificationThresholds(BaseModel):
    # Sends of one email or webhook message before it is failed (F4, FR-F4-007).
    max_attempts: int = Field(ge=1)
    # A message `sending` this long has lost its worker; the sweep re-queues it.
    stuck_after_sec: int = Field(ge=1)
    # In-app messages older than this are deleted (FR-F4-010).
    in_app_retention_days: int = Field(ge=1)


TierName = Literal["standard", "business", "enterprise"]


class SlaThresholds(BaseModel):
    # Share of a clock's target at which its warning fires (F1, BR-F1-08).
    warn_at_percent: float = Field(gt=0, lt=100)
    # Share of the target at which a breach is escalated to managers.
    escalate_at_percent: float = Field(gt=100)
    # From this day (MM-DD) a calendar with no holidays for next year is reported.
    holidays_reminder_month_day: str = Field(pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
    # The starting priority a customer's tier raises a ticket to, never lowers (F1 BR-F1-16).
    tier_floor: dict[TierName, Literal["P1", "P2", "P3", "P4"]]


class RequesterThresholds(BaseModel):
    # Minutes without a turn after which a chat conversation ends (F3, BR-F3-02).
    conversation_idle_minutes: int = Field(ge=1)
    # Earlier turns of the conversation sent to ai-engine with a new one (BR-F3-01).
    max_prior_turns: int = Field(ge=0)
    # Days after resolution a requester may reopen; later, a linked ticket (BR-F3-08).
    reopen_window_days: int = Field(ge=1)
    # Days of completed tickets My tickets lists after the open ones.
    list_resolved_days: int = Field(ge=1)
    # Business days a ticket waits on its requester before it is resolved (BR-F3-11).
    auto_close_after_business_days: int = Field(ge=1)
    # A rating at or below this alerts the team lead (UC-F3-05 3x).
    low_rating_at_most: int = Field(ge=1, le=5)


class SecurityThresholds(BaseModel):
    # Repeats of one kind on one ticket (else user) within this join one alert (F8, BR-F8-03).
    group_window_minutes: int = Field(ge=1)
    # Refused calls by one user within the window that make an access_denied_burst (BR-F8-08).
    access_denied_burst: int = Field(ge=1)
    access_denied_window_minutes: int = Field(ge=1)
    # Business minutes to acknowledge, per severity (BR-F8-04).
    ack_business_minutes: dict[str, int]

    @field_validator("ack_business_minutes")
    @classmethod
    def every_severity(cls, value: dict[str, int]) -> dict[str, int]:
        """One target for each of critical, high and medium, all positive."""
        if set(value) != {"critical", "high", "medium"} or min(value.values()) < 1:
            raise ValueError("needs critical, high and medium, each at least 1")
        return value


class ReportsThresholds(BaseModel):
    # Decisions a reviewer needs in the window before the rubber-stamp flag applies (F10).
    min_decisions_for_flag: int = Field(ge=1)
    list_page_size: int = Field(ge=1)
    # Weeks before and after a page's publication that gap closure compares.
    gap_closure_weeks: int = Field(ge=1)
    # Default report windows (days, KB trend weeks, rollout agreement days).
    window_days: int = Field(ge=1)
    kb_weeks: int = Field(ge=1)
    rollout_days: int = Field(ge=1)
    # The Work summary: days of its flow chart, the ages (days) that split its age chart, the
    # tickets a finding needs, and how many times the usual figure stands out.
    insight_flow_days: int = Field(ge=2)
    insight_age_days: list[int] = Field(min_length=1)
    insight_min_tickets: int = Field(ge=1)
    insight_factor: float = Field(gt=1)

    @field_validator("insight_age_days")
    @classmethod
    def rising_ages(cls, value: list[int]) -> list[int]:
        """Positive ages, each above the one before."""
        if min(value) < 1 or value != sorted(set(value)):
            raise ValueError("needs positive ages in rising order")
        return value


class KbGapsThresholds(BaseModel):
    # Refused tickets of the last `window_days` form the weekly gap report (F6).
    window_days: int = Field(ge=1)
    # Cosine to a cluster's centroid for a ticket to join it.
    cluster_similarity: float = Field(gt=0, le=1)
    min_cluster_size: int = Field(ge=2)
    # A cluster whose nearest live chunk is at least this similar is `update`, else `gap`.
    update_similarity: float = Field(gt=0, le=1)
    # A dismissed topic stays out of reports this long.
    dismiss_days: int = Field(ge=1)


class AssignmentThresholds(BaseModel):
    # Shortest note a manual reassignment carries (F2, BR-F2-05).
    reassign_note_min_chars: int = Field(ge=1)
    team_sweep_minutes: int = Field(ge=1)


class AccessThresholds(BaseModel):
    department_max_depth: int = Field(ge=1)
    mover_review_days: int = Field(ge=1)
    expiry_notice_hours: int = Field(ge=1)
    review_default_days: int = Field(ge=1)
    review_reminder_days: int = Field(ge=1)
    import_max_rows: int = Field(ge=1)


class AgentThresholds(BaseModel):
    # Model calls, tool calls and model tokens (in + out) one turn may use (FR-F15-015).
    max_steps: int = Field(ge=1)
    max_tool_calls_per_turn: int = Field(ge=0)
    max_model_tokens_per_turn: int = Field(ge=1)
    # Read calls one turn may make, None for F15's one cap on every call (F17 FR-F17-011).
    max_read_calls_per_turn: int | None = Field(ge=0)
    # Reads one step may make for free after its write (F17 FR-F17-011).
    max_free_reads_per_step: int = Field(ge=0)
    # A console turn's model calls and tokens, in place of the two above (F17 §h.3).
    console_max_steps: int = Field(ge=1)
    console_max_model_tokens_per_turn: int = Field(ge=1)
    # Lifetime of an agent turn's access token (F15, BR-F15-02).
    token_ttl_seconds: int = Field(ge=1)
    # Lifetimes of a pending confirm and a human-only draft (BR-F15-06, BR-F15-07).
    confirm_ttl_minutes: int = Field(ge=1)
    draft_ttl_hours: int = Field(ge=1)
    # Earlier turns a new one carries (BR-F15-17), and minutes before an idle conversation ends.
    max_earlier_turns: int = Field(ge=0)
    conversation_idle_minutes: int = Field(ge=1)
    # Conversations the history list returns, newest first (F15).
    history_limit: int = Field(ge=1)
    # Buttons on one choice card, and the characters a hand-off's summary may hold (BR-F15-21, -23).
    max_choices: int = Field(ge=1)
    max_handoff_summary_chars: int = Field(ge=1)
    # The probability below which Jev's choice of a step hands the turn off, None for none (ADR-0052).
    min_decision_confidence: float | None = Field(ge=0, le=1)
    # The probability at which Jev's yes/no puts an item on a reply's card, None for the model's own.
    min_choice_confidence: float | None = Field(ge=0, le=1)
    # The guard refusals one turn may take before the next hands it off (ADR-0054).
    max_guard_refusals: int = Field(ge=0)
    # Pending confirm changes one turn may propose as a group (ADR-0047, F16).
    max_actions_per_turn: int = Field(ge=1)


class InfraThresholds(BaseModel):
    # Caps on one structured query of metrics, logs or traces (BR-F17-12).
    max_range_hours: int = Field(ge=1)
    min_step_seconds: int = Field(ge=1)
    max_series: int = Field(ge=1)
    max_log_docs: int = Field(ge=1)
    max_spans: int = Field(ge=1)
    max_result_bytes: int = Field(ge=1)
    # The most selectors one raw PromQL query may hold (FR-F17-005).
    max_selectors: int = Field(ge=1)
    # RE2's memory for one raw PromQL regex, and the most regex matchers one query may hold.
    max_regex_kib: int = Field(ge=1)
    max_regex_matchers: int = Field(ge=1)
    # How far past now a query's range may end (ADR-0054 R4).
    max_future_minutes: int = Field(ge=0)


class CuesThresholds(BaseModel):
    # A ticket's cue window, resources per run and rows per overview query (F17 §o).
    lookback_minutes: int = Field(ge=0)
    max_resources: int = Field(ge=1)
    overview_top: int = Field(ge=1)
    # A cue's metric step and rate range, and the error lines it shows.
    step_seconds: int = Field(ge=1)
    log_lines: int = Field(ge=1)
    # The most points a resource's metric cue, and the overview's IOPS cue, read per series.
    max_points: int = Field(ge=2)
    overview_points: int = Field(ge=2)
    # Seconds a person waits between re-checks of one ticket's cues (ADR-0075).
    recheck_cooldown_seconds: int = Field(ge=0)
    # Minutes before now a re-check reads (ADR-0075).
    recheck_window_minutes: int = Field(ge=1)


class HelpBoxThresholds(BaseModel):
    # The most Help Box tickets one person may file in an hour (ADR-0069).
    max_per_hour: int = Field(ge=1)


class EnrichmentThresholds(BaseModel):
    # What a Help Box ticket's report-time cues read (ADR-0069).
    changes_lookback_minutes: int = Field(ge=1)
    max_changes: int = Field(ge=1)
    history_days: int = Field(ge=1)
    console_lines: int = Field(ge=1)
    max_events: int = Field(ge=1)
    failure_burst: int = Field(ge=2)
    quota_near_ratio: float = Field(gt=0, le=1)


class SolvedBeforeThresholds(BaseModel):
    # Which resolved tickets are shown beside a ticket, and how much of each (F20, ADR-0076).
    min_similarity: float = Field(ge=0, le=1)
    close_similarity: float = Field(ge=0, le=1)
    window_days: int = Field(ge=1)
    max_shown: int = Field(ge=1)
    excerpt_chars: int = Field(ge=1)


class BriefThresholds(BaseModel):
    # The catch-up brief: what it reads and how much of the model's answer it keeps (F21, ADR-0077).
    min_items: int = Field(ge=1)
    long_thread_items: int = Field(ge=1)
    max_input_items: int = Field(ge=2)
    head_items: int = Field(ge=1)
    max_item_chars: int = Field(ge=1)
    max_lines_per_section: int = Field(ge=1)
    max_line_chars: int = Field(ge=1)

    @model_validator(mode="after")
    def _head_fits(self) -> "BriefThresholds":
        if self.head_items >= self.max_input_items:
            raise ValueError("brief.head_items must be below brief.max_input_items")
        return self


class ReplyDraftThresholds(BaseModel):
    # The reply draft: what it reads, how much it keeps, how often (F22, ADR-0078).
    max_input_items: int = Field(ge=2)
    head_items: int = Field(ge=1)
    max_item_chars: int = Field(ge=1)
    max_kb_passages: int = Field(ge=1)
    max_cues: int = Field(ge=1)
    max_similar: int = Field(ge=1)
    max_statements: int = Field(ge=1)
    max_questions: int = Field(ge=0)
    max_line_chars: int = Field(ge=1)
    max_per_person_per_hour: int = Field(ge=1)
    link_window_minutes: int = Field(ge=1)

    @model_validator(mode="after")
    def _head_fits(self) -> "ReplyDraftThresholds":
        if self.head_items >= self.max_input_items:
            raise ValueError("reply_draft.head_items must be below reply_draft.max_input_items")
        return self


class TagTuningThresholds(BaseModel):
    # How a tag's description is evaluated: the fewest test tickets, a wording test's most, the F1
    # that passes, and the period whose unconfirmed AI tags are left out (ADR-0080).
    min_target_cases: int = Field(ge=1)
    min_other_cases: int = Field(ge=0)
    max_wording_cases: int = Field(ge=2)
    ready_f1: float = Field(gt=0, le=1)
    faulty_tags_from: AwareDatetime
    faulty_tags_until: AwareDatetime


class PlansThresholds(BaseModel):
    # Runbook plans (F23, ADR-0079): when a live plan may act again, when its goal is checked,
    # the shadow period, the approval floors and the offline loop's limits.
    recent_run_minutes: int = Field(ge=1)
    max_cue_age_minutes: int = Field(ge=1)
    stop_lookback_days: int = Field(ge=1)
    recheck_delay_seconds: int = Field(ge=0)
    shadow_days: int = Field(ge=0)
    goal_check_timeout_minutes: int = Field(ge=1)
    max_failures_in_a_row: int = Field(ge=1)
    min_precision: float = Field(gt=0, le=1)
    min_true_fires: int = Field(ge=1)
    min_counterexamples: int = Field(ge=1)
    min_shadow_results: int = Field(ge=1)
    min_predicate_impact: int = Field(ge=1)
    min_covered_starts: int = Field(ge=1)
    min_runs_to_draft: int = Field(ge=1)
    max_predicates: int = Field(ge=1)
    max_rounds: int = Field(ge=1)
    holdout_fraction: float = Field(gt=0, lt=1)
    validation_fraction: float = Field(gt=0, lt=1)
    history_days: int = Field(ge=1)
    max_cases: int = Field(ge=1)
    max_failures_shown: int = Field(ge=1)
    max_successes_shown: int = Field(ge=1)
    loop_timeout_minutes: int = Field(ge=1)
    loop_late_minutes: int = Field(ge=1)
    # The presets a context may compare a number belief with, beside a typed limit (BR-F23-03).
    bounds: dict[str, float]

    @model_validator(mode="after")
    def _splits_fit(self) -> "PlansThresholds":
        if self.holdout_fraction + self.validation_fraction >= 1:
            raise ValueError("plans.holdout_fraction + validation_fraction must be below 1")
        return self


class Thresholds(BaseModel):
    """Loaded from config/thresholds.yaml. Passed as a parameter everywhere
    it's used — never imported as a global — so it can be varied in tests
    and snapshotted verbatim into `routing_decisions.thresholds_used`."""

    version: str
    calibration_source: str
    retrieval: RetrievalThresholds
    incident: IncidentThresholds
    fewshot: FewshotThresholds
    budget: BudgetThresholds
    alerts: AlertThresholds
    classification: ClassificationThresholds
    masking: MaskingThresholds
    lifecycle: LifecycleThresholds
    access_denied: AccessDeniedThresholds
    pii_reveal: PiiRevealThresholds
    identity: IdentityThresholds
    notifications: NotificationThresholds
    assignment: AssignmentThresholds
    sla: SlaThresholds
    requester: RequesterThresholds
    security: SecurityThresholds
    kb_gaps: KbGapsThresholds
    reports: ReportsThresholds
    access: AccessThresholds
    agent: AgentThresholds
    infra: InfraThresholds
    cues: CuesThresholds
    help_box: HelpBoxThresholds
    enrichment: EnrichmentThresholds
    events: EventsThresholds
    solved_before: SolvedBeforeThresholds
    brief: BriefThresholds
    reply_draft: ReplyDraftThresholds
    plans: PlansThresholds
    tag_tuning: TagTuningThresholds

    @property
    def retrieval_floor(self) -> float:
        return self.retrieval.floor


THRESHOLDS_PATH = env_path("THRESHOLDS_PATH")

# The demo knowledge base snapshot (repo-root demo_kb/), read by
# `manage.py load_demo_kb`. docker-compose mounts it at the same place.
DEMO_KB_DIR = env_path("DEMO_KB_DIR")


def load_thresholds() -> Thresholds:
    # encoding is explicit: without it Python uses the locale default, which is
    # cp1252 on Windows, and thresholds.yaml carries non-ASCII (the 🔧 markers on
    # unfitted values, ⚠️ on the calibration warnings). Those used to decode into
    # silent mojibake — cp1252 happens to map every byte of 🔧 — until a
    # character containing 0x8f made it throw, taking core-api's boot with it.
    # Same defect as the golden-set loader fixed in evals/suites/golden_utils.py.
    with open(THRESHOLDS_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return Thresholds(**data)


THRESHOLDS = load_thresholds()
if THRESHOLDS.agent.token_ttl_seconds < AI_ENGINE_AGENT_READ_TIMEOUT_SEC:
    raise ImproperlyConfigured(
        "agent.token_ttl_seconds must be at least AI_ENGINE_AGENT_READ_TIMEOUT_SEC"
    )

CELERY_BEAT_SCHEDULE["events-purge"] = {
    "task": "events.purge",
    "schedule": crontab(hour=3, minute=0),
}
CELERY_BEAT_SCHEDULE["plans-goal-sweep"] = {
    "task": "plans.goal_sweep",
    "schedule": THRESHOLDS.plans.goal_check_timeout_minutes * 60.0,
}
CELERY_BEAT_SCHEDULE["lifecycle-idle-sweep"] = {
    "task": "apps.lifecycle.tasks.idle_sweep",
    "schedule": THRESHOLDS.lifecycle.idle_sweep_minutes * 60.0,
}
CELERY_BEAT_SCHEDULE["team-sweep"] = {
    "task": "apps.teams.tasks.team_sweep",
    "schedule": THRESHOLDS.assignment.team_sweep_minutes * 60.0,
}
CELERY_BEAT_SCHEDULE["identity-sync"] = {
    "task": "apps.accounts.tasks.identity_sync",
    "schedule": THRESHOLDS.identity.sync_interval_minutes * 60.0,
}
CELERY_BEAT_SCHEDULE["agent-sweep"] = {
    "task": "agent.sweep",
    "schedule": AGENT_SWEEP_INTERVAL_SEC,
}
CELERY_BEAT_SCHEDULE["categories-review-drift-sweep"] = {
    "task": "categories.review_drift_sweep",
    "schedule": 3600.0,
}
CELERY_TASK_ROUTES = {
    "agent.run_turn": {"queue": "agent"},
    "infra.ticket_cues": {"queue": "infra"},
    "infra.linked_cues": {"queue": "infra"},
    "infra.plan_recheck_cues": {"queue": "infra"},
    "plans.consider": {"queue": "infra"},
    "plans.check_goal": {"queue": "infra"},
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL")},
}
