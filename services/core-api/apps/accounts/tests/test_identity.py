"""Signing in through Keycloak, rights from its claims, and losing access when it says so (F13)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import jwt
import pytest
from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import Client

from apps.accounts.models import IdentitySyncRun, RefreshSession, User
from apps.accounts.tests.fake_keycloak import FakeKeycloak, Person, new_key
from apps.accounts.services.identity_sync import IdentitySync
from apps.accounts.clients.oidc import Identities, Keycloak, oidc_sign_in
from apps.accounts.services.sessions import SignInError, SignInRefusal
from apps.audit.models import AuditLog
from apps.notifications.models import Message
from apps.core.testing import api_client_with
from apps.teams.models import Team, TeamMembership

pytestmark = pytest.mark.django_db

CALLBACK = "http://localhost:3001/auth/callback"
VERIFIER = "v" * 43


@pytest.fixture
def realm(monkeypatch) -> FakeKeycloak:
    fake = FakeKeycloak()
    keycloak = Keycloak()
    monkeypatch.setattr(
        keycloak,
        "http",
        # httpx._client.Client: the autouse ai-engine stub replaces httpx.Client.
        lambda: httpx._client.Client(transport=httpx.MockTransport(fake.handle)),
    )
    monkeypatch.setattr(oidc_sign_in, "keycloak", keycloak)
    fake.keycloak = keycloak  # type: ignore[attr-defined]
    return fake


@pytest.fixture
def teams() -> None:
    for slug in ("network", "hardware", "access"):
        Team.objects.get_or_create(slug=slug, defaults={"name": slug.title()})


def exchange(code: str, *, client: str = "chat", nonce: str = "nonce-1", **body: Any):
    payload = {"code": code, "code_verifier": VERIFIER, "nonce": nonce, "redirect_uri": CALLBACK}
    return Client().post(
        "/api/auth/oidc/exchange",
        {**payload, **body},
        content_type="application/json",
        headers={"X-Auth-Client": client},
    )


def sign_in(realm: FakeKeycloak, person: Person, client: str = "admin"):
    return exchange(realm.code_for(person), client=client)


def local_login(username: str, password: str):
    return Client().post(
        "/api/auth/login",
        {"username": username, "password": password},
        content_type="application/json",
        headers={"X-Auth-Client": "admin"},
    )


def me(access: str):
    return api_client_with(access).get("/api/accounts/me")


def events(name: str) -> list[AuditLog]:
    return list(AuditLog.objects.filter(event=name).order_by("occurred_at"))


def sync(realm: FakeKeycloak) -> IdentitySyncRun | None:
    return IdentitySync(realm.keycloak, Identities()).run()  # type: ignore[attr-defined]


def lan_person(**overrides: Any) -> Person:
    """Nguyễn Thị Lan, an employee in Finance."""
    fields: dict[str, Any] = {
        "username": "lan.nt",
        "roles": ["employee"],
        "groups": ["/finance"],
        "name": "Nguyễn Thị Lan",
    }
    return Person(**{**fields, **overrides})


class TestSignIn:
    def test_first_sign_in_creates_the_user(self, realm):
        """AC-F13-01."""
        lan = realm.add(lan_person(sub="3f9b2c41-7d0e-4a8e-9c55-1b2e8f6d0a12"))

        response = sign_in(realm, lan, client="chat")

        assert response.status_code == 200
        user = User.objects.get(external_id=lan.sub)
        assert (user.username, user.role, user.auth_source) == ("lan.nt", "employee", "oidc")
        assert not user.has_usable_password()
        assert "st_refresh_chat" in response.cookies
        assert len(events("identity_provisioned")) == 1
        (login,) = events("auth_login")
        assert login.payload["method"] == "oidc"
        assert me(response.json()["access"]).status_code == 200

    def test_keycloak_roles_never_grant_rights(self, realm):
        """ADR-0042: a first sign-in is an employee, whatever Keycloak holds."""
        duc = realm.add(Person(username="duc.tm", roles=["manager", "workflow_admin"]))

        body = me(sign_in(realm, duc).json()["access"]).json()

        assert (body["role"], body["capabilities"]) == ("employee", [])

    def test_a_returning_user_keeps_the_rights_set_here(self, realm):
        """ADR-0042."""
        duc = realm.add(Person(username="duc.tm", roles=["employee"]))
        sign_in(realm, duc)
        User.objects.filter(external_id=duc.sub).update(role="technician")
        duc.roles = []

        body = me(sign_in(realm, duc).json()["access"]).json()

        assert body["role"] == "technician"

    def test_a_forged_id_token_is_refused(self, realm, monkeypatch):
        """AC-F13-09: signed by a key Keycloak never published."""
        lan = realm.add(lan_person())
        forger = new_key()
        monkeypatch.setattr(
            realm,
            "id_token",
            lambda person, nonce, **kw: realm.sign(
                {
                    "iss": realm.base,
                    "aud": "smart-ticket",
                    "sub": person.sub,
                    "iat": int(time.time()),
                    "exp": int(time.time()) + 300,
                    "nonce": nonce,
                },
                key=forger,
            ),
        )

        response = sign_in(realm, lan)

        assert response.status_code == 401
        assert response.json()["code"] == "oidc_token_invalid"
        assert not User.objects.exists()

    @pytest.mark.parametrize(
        "override",
        [
            {"aud": "another-client"},
            {"iss": "https://evil.example.com/realms/x"},
            {"exp": int(time.time()) - 120},
        ],
        ids=["audience", "issuer", "expired"],
    )
    def test_a_token_for_someone_else_is_refused(self, realm, monkeypatch, override):
        """FR-F13-002."""
        lan = realm.add(lan_person())
        original = realm.id_token
        monkeypatch.setattr(realm, "id_token", lambda p, n: original(p, n, **override))

        assert sign_in(realm, lan).json()["code"] == "oidc_token_invalid"

    def test_a_nonce_mismatch_is_refused(self, realm):
        lan = realm.add(lan_person())

        response = exchange(realm.code_for(lan, nonce="the-real-one"), nonce="replayed")

        assert response.json()["code"] == "oidc_token_invalid"

    def test_an_unknown_redirect_uri_is_refused(self, realm):
        lan = realm.add(lan_person())

        response = exchange(realm.code_for(lan), redirect_uri="https://evil.example.com/cb")

        assert response.status_code == 400
        assert response.json()["code"] == "redirect_uri_not_allowed"

    def test_a_used_code_is_refused(self, realm):
        lan = realm.add(lan_person())
        code = realm.code_for(lan)

        assert exchange(code).status_code == 200
        assert exchange(code).json()["code"] == "oidc_token_invalid"

    def test_a_local_user_with_the_same_verified_email_is_linked(self, realm, django_user_model):
        """UC-F13-01 5a."""
        local = django_user_model.objects.create_user(
            username="lan", email="lan.nt@congty.vn", password="x"
        )
        lan = realm.add(lan_person())

        sign_in(realm, lan)

        local.refresh_from_db()
        assert (local.external_id, local.auth_source) == (lan.sub, "oidc")
        assert len(events("identity_linked")) == 1
        assert User.objects.count() == 1

    def test_an_unverified_email_is_not_linked(self, realm, django_user_model):
        django_user_model.objects.create_user(
            username="lan", email="lan.nt@congty.vn", password="x"
        )
        lan = realm.add(lan_person(email_verified=False))

        sign_in(realm, lan)

        assert User.objects.filter(external_id=lan.sub).get().username == "lan.nt"
        assert User.objects.count() == 2

    def test_a_taken_username_gets_a_suffix(self, realm, django_user_model):
        """UC-F13-02 1a."""
        django_user_model.objects.create_user(username="lan.nt", email="other@x.vn", password="x")
        lan = realm.add(lan_person(sub="3f9b2c41-7d0e-4a8e-9c55-1b2e8f6d0a12"))

        sign_in(realm, lan)

        assert User.objects.get(external_id=lan.sub).username == "lan.nt-3f9b2c41"

    def test_the_sign_in_config_names_the_authorize_url(self, realm):
        body = Client().get("/api/auth/oidc/config").json()

        assert body["authorize_url"].endswith("/protocol/openid-connect/auth")
        assert body["client_id"] == "smart-ticket"


class TestKeycloakDown:
    def test_keycloak_down_does_not_end_existing_sessions(self, realm, settings):
        """AC-F13-06 (the sign-in page sees the outage once OIDC_MIN_REFETCH_SEC has passed)."""
        settings.OIDC_MIN_REFETCH_SEC = 0
        lan = realm.add(lan_person())
        client = Client()
        signed_in = client.post(
            "/api/auth/oidc/exchange",
            {
                "code": realm.code_for(lan),
                "code_verifier": VERIFIER,
                "nonce": "nonce-1",
                "redirect_uri": CALLBACK,
            },
            content_type="application/json",
            headers={"X-Auth-Client": "chat"},
        )
        assert signed_in.status_code == 200
        realm.down = True

        refreshed = client.post("/api/auth/refresh", headers={"X-Auth-Client": "chat"})
        newcomer = Client().get("/api/auth/oidc/config")

        assert refreshed.status_code == 200
        assert newcomer.status_code == 502
        assert newcomer.json()["code"] == "idp_unavailable"


class TestLocalSignIn:
    def test_local_login_refuses_everyone_alike(self, django_user_model, glass_user):
        """AC-F13-07 (v0.6.3): a normal user, an unknown name and a wrong break-glass password
        get the same answer, so nobody learns which accounts are break-glass."""
        django_user_model.objects.create_user(username="duc.tm", password="x", role="technician")

        answers = [
            local_login(username, password)
            for username, password in (("duc.tm", "x"), ("nobody", "x"), ("glass", "wrong"))
        ]

        assert {(a.status_code, a.content) for a in answers} == {
            (401, b'{"detail": "invalid username or password"}')
        }
        assert not RefreshSession.objects.exists()
        reasons = [a.payload["reason"] for a in events("auth_login_failed")]
        assert reasons == ["local_login_disabled", "local_login_disabled", "invalid_credentials"]

    def test_break_glass_use_alerts_security(self, glass_user, security_user):
        """AC-F13-08: the audit row, and a mandatory "Break-glass sign-in" notice to security."""
        response = Client().post(
            "/api/auth/login",
            {"username": "glass", "password": "x"},
            content_type="application/json",
            headers={"X-Auth-Client": "admin"},
        )

        assert response.status_code == 200
        (alert,) = events("security_alert")
        assert alert.payload["reason"] == "break_glass_used"
        assert events("auth_login")[0].payload["method"] == "local"
        notices = Message.objects.filter(user=security_user, event="identity.break_glass_used")
        assert sorted(notices.values_list("channel", flat=True)) == ["email", "in_app"]
        assert notices.get(channel="in_app").subject == "Đăng nhập khẩn cấp: glass"

    def test_break_glass_locks_after_repeated_failures(self, glass_user, settings):
        """FR-F13-009: once locked, even the right password is refused, with the same answer."""
        attempts = settings.THRESHOLDS.identity.local_max_failures

        statuses = [local_login("glass", "wrong").status_code for _ in range(attempts)]
        locked = local_login("glass", "x")

        assert statuses == [401] * attempts
        assert locked.status_code == 401
        assert events("auth_login_failed")[-1].payload["reason"] == "account_locked"
        assert not RefreshSession.objects.exists()

    def test_old_failures_fall_out_of_the_window(self, glass_user, settings):
        """FR-F13-009: failures count only within identity.local_failure_window_minutes."""
        from datetime import timedelta

        from django.utils import timezone

        attempts = settings.THRESHOLDS.identity.local_max_failures
        for _ in range(attempts - 1):
            local_login("glass", "wrong")
        window = settings.THRESHOLDS.identity.local_failure_window_minutes
        User.objects.filter(pk=glass_user.pk).update(
            last_failed_login_at=timezone.now() - timedelta(minutes=window + 1)
        )
        local_login("glass", "wrong")

        assert local_login("glass", "x").status_code == 200

    def test_break_glass_only_manager(self, django_user_model):
        """BR-F13-06: the database refuses a break-glass flag on any other role."""
        with pytest.raises(IntegrityError), transaction.atomic():
            django_user_model.objects.create_user(
                username="x", password="x", role="technician", is_break_glass=True
            )


class TestLeavers:
    def test_backchannel_logout_revokes_all_families(self, realm):
        """AC-F13-05, back-channel delivered."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        first = sign_in(realm, duc).json()["access"]
        second = sign_in(realm, duc, client="chat").json()["access"]

        response = Client().post(
            "/api/auth/oidc/backchannel-logout", {"logout_token": realm.logout_token(duc)}
        )

        assert response.status_code == 200
        assert me(first).status_code == me(second).status_code == 401
        assert len(events("auth_backchannel_logout")) == 1

    def test_a_logout_token_that_is_not_one_is_refused(self, realm):
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        access = sign_in(realm, duc).json()["access"]

        response = Client().post(
            "/api/auth/oidc/backchannel-logout",
            {"logout_token": realm.logout_token(duc, events={})},
        )

        assert response.status_code == 400
        assert response.json()["code"] == "logout_token_invalid"
        assert me(access).status_code == 200

    def test_sync_ends_a_disabled_users_sessions(self, realm):
        """AC-F13-05, back-channel not delivered: the next sync ends it."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        access = sign_in(realm, duc).json()["access"]
        duc.enabled = False

        run = sync(realm)

        assert run is not None and run.ok and run.changed == 1
        assert me(access).status_code == 401
        assert User.objects.get(external_id=duc.sub).is_active is False
        assert events("identity_deactivated")[0].payload["reason"] == "disabled_in_keycloak"

    def test_a_returning_user_is_reactivated(self, realm):
        """UC-F13 state: inactive → active on the next sign-in with access."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)
        duc.enabled = False
        sync(realm)
        duc.enabled = True

        response = sign_in(realm, duc)

        assert response.status_code == 200
        assert User.objects.get(external_id=duc.sub).is_active is True

    def test_sync_never_changes_rights(self, realm):
        """ADR-0042."""
        tu = realm.add(Person(username="tu.dv", roles=["manager"]))
        access = sign_in(realm, tu).json()["access"]
        User.objects.filter(external_id=tu.sub).update(role="technician")
        tu.roles = []

        sync(realm)

        assert me(access).json()["role"] == "technician"

    def test_keycloak_groups_never_change_teams(self, realm, teams):
        """ADR-0041."""
        mai = realm.add(
            Person(username="mai.bn", roles=["technician"], groups=["/it/network/lead"])
        )
        access = sign_in(realm, mai).json()["access"]
        user = User.objects.get(external_id=mai.sub)
        TeamMembership.objects.create(team=Team.objects.get(slug="access"), user=user)
        mai.groups = ["/it/hardware"]

        sync(realm)
        sign_in(realm, mai)

        assert me(access).json()["teams"] == [{"team": "access", "role": "member"}]

    def test_failed_keycloak_read_deactivates_nobody(self, realm):
        """AC-F13-10."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        access = sign_in(realm, duc).json()["access"]
        duc.enabled = False
        realm.admin_status = 503

        runs = [sync(realm) for _ in range(4)]

        assert [r.ok for r in runs if r] == [False] * 4
        assert User.objects.get(external_id=duc.sub).is_active is True
        assert me(access).status_code == 200
        assert len(events("identity_sync_failed")) == 1

    def test_keycloak_unreachable_during_sync_deactivates_nobody(self, realm):
        """BR-F13-08."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)
        realm.down = True

        run = sync(realm)

        assert run is not None and not run.ok
        assert User.objects.get(external_id=duc.sub).is_active is True

    def test_a_second_sync_changes_nothing(self, realm):
        """Idempotent: the second run finds nothing to do."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)

        first, second = sync(realm), sync(realm)

        assert first is not None and second is not None
        assert (first.changed, second.changed) == (0, 0)


class TestLinking:
    def test_a_break_glass_account_is_never_linked(self, realm, django_user_model):
        """A break-glass manager's company sign-in gets its own user; the local account stays local."""
        glass = django_user_model.objects.create_user(
            username="glass",
            email="huy.pq@congty.vn",
            password="x",
            role="manager",
            is_break_glass=True,
        )
        huy = realm.add(Person(username="huy.pq", roles=["manager"], email="huy.pq@congty.vn"))

        response = sign_in(realm, huy)

        assert response.status_code == 200
        glass.refresh_from_db()
        assert (glass.external_id, glass.auth_source, glass.is_break_glass) == (None, "local", True)
        assert User.objects.get(external_id=huy.sub).username == "huy.pq"
        assert events("identity_link_skipped")[0].payload["reason"] == "break_glass"

    def test_a_break_glass_account_is_never_synced(self, realm, django_user_model):
        """Even marked oidc with a sub Keycloak doesn't know, the sync leaves it alone."""
        glass = django_user_model.objects.create_user(
            username="glass",
            password="x",
            role="manager",
            is_break_glass=True,
            auth_source="oidc",
            external_id="not-in-keycloak",
        )

        run = sync(realm)

        assert run is not None and run.ok and run.checked == 0
        glass.refresh_from_db()
        assert glass.is_active

    @pytest.mark.parametrize("second_match", [True, False], ids=["ambiguous", "inactive"])
    def test_an_ambiguous_or_inactive_match_is_not_linked(
        self, realm, django_user_model, second_match
    ):
        first = django_user_model.objects.create_user(
            username="lan", email="lan.nt@congty.vn", password="x"
        )
        if second_match:
            django_user_model.objects.create_user(
                username="lan2", email="LAN.NT@congty.vn", password="x"
            )
        else:
            first.is_active = False
            first.save(update_fields=["is_active"])
        lan = realm.add(lan_person())

        sign_in(realm, lan)

        first.refresh_from_db()
        assert first.external_id is None
        assert User.objects.get(external_id=lan.sub).username == "lan.nt"
        reason = events("identity_link_skipped")[0].payload["reason"]
        assert reason == ("ambiguous_email" if second_match else "inactive")

    def test_a_linked_user_loses_the_local_password(self, realm, django_user_model):
        local = django_user_model.objects.create_user(
            username="lan", email="lan.nt@congty.vn", password="x"
        )

        sign_in(realm, realm.add(lan_person()))

        local.refresh_from_db()
        assert not local.has_usable_password()


class TestTokenChecks:
    def test_a_token_without_exp_is_refused(self, realm, monkeypatch):
        """FR-F13-002: exp is required, not merely checked when present."""
        lan = realm.add(lan_person())
        original = realm.id_token

        def no_exp(person, nonce):
            claims = jwt.decode(original(person, nonce), options={"verify_signature": False})
            claims.pop("exp")
            return realm.sign(claims)

        monkeypatch.setattr(realm, "id_token", no_exp)

        assert sign_in(realm, lan).json()["code"] == "oidc_token_invalid"

    def test_unknown_key_ids_dont_each_reach_keycloak(self, realm):
        """Random back-channel tokens can't turn into one Keycloak call each."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)
        before = len(realm.calls)

        for i in range(5):
            token = realm.sign(
                {"iss": "x", "aud": "smart-ticket", "sub": duc.sub, "iat": 0, "exp": 0},
                kid=f"unknown-{i}",
            )
            Client().post("/api/auth/oidc/backchannel-logout", {"logout_token": token})

        assert len(realm.calls) == before

    def test_a_garbled_keycloak_answer_is_idp_unavailable(self, realm):
        realm.garbled = True

        response = Client().get("/api/auth/oidc/config")

        assert response.status_code == 502
        assert response.json()["code"] == "idp_unavailable"


class TestSyncRobustness:
    def test_an_expired_admin_token_is_replaced_mid_run(self, realm):
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)
        realm.admin_expired_once = True

        run = sync(realm)

        assert run is not None and run.ok
        assert realm.admin_tokens == 2

    def test_an_unexpected_read_error_is_a_failed_run(self, realm, monkeypatch):
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        sign_in(realm, duc)
        monkeypatch.setattr(
            IdentitySync, "read_one", lambda *a: (_ for _ in ()).throw(KeyError("name"))
        )

        run = sync(realm)

        assert run is not None and not run.ok
        assert "KeyError" in run.error
        assert User.objects.get(external_id=duc.sub).is_active

    def test_one_users_failure_doesnt_stop_the_others(self, realm, monkeypatch):
        """A user whose change fails is rolled back and reported; the rest still change."""
        duc = realm.add(Person(username="duc.tm", roles=["technician"]))
        mai = realm.add(Person(username="mai.bn", roles=["technician"]))
        sign_in(realm, duc)
        sign_in(realm, mai)
        duc.enabled = mai.enabled = False
        real_deprovision = Identities.deprovision

        def flaky(self, user, reason):
            if user.username == "duc.tm":
                raise IntegrityError("boom")
            real_deprovision(self, user, reason)

        monkeypatch.setattr(Identities, "deprovision", flaky)

        run = sync(realm)

        assert run is not None and not run.ok and "duc.tm" in run.error
        assert User.objects.get(external_id=duc.sub).is_active is True
        assert User.objects.get(external_id=mai.sub).is_active is False


class TestOutageAndBreakGlass:
    def test_an_outage_is_remembered_between_sign_in_pages(self, realm, settings):
        """While Keycloak is down, sign-in pages don't each wait on it (OIDC_MIN_REFETCH_SEC)."""
        settings.OIDC_MIN_REFETCH_SEC = 60
        realm.down = True

        answers = [Client().get("/api/auth/oidc/config") for _ in range(5)]

        assert {a.json()["code"] for a in answers} == {"idp_unavailable"}
        assert realm.attempts == 1

    def test_a_malformed_discovery_is_idp_unavailable(self, realm, monkeypatch):
        original = realm.handle

        def without_jwks(request):
            response = original(request)
            if str(request.url).endswith("/.well-known/openid-configuration"):
                body = response.json()
                body.pop("jwks_uri")
                return httpx.Response(200, json=body)
            return response

        monkeypatch.setattr(realm, "handle", without_jwks)

        response = Client().get("/api/auth/oidc/config")

        assert response.json()["code"] == "idp_unavailable"

    def test_a_keycloak_user_cant_be_made_break_glass(self, realm):
        from io import StringIO

        from django.core.management import CommandError, call_command

        huy = realm.add(Person(username="huy.pq", roles=["manager"]))
        sign_in(realm, huy)

        with pytest.raises(CommandError, match="must be local"):
            call_command("set_break_glass", "huy.pq", stdout=StringIO())

    def test_a_break_glass_account_met_at_sign_in_is_refused(self, realm, security_user):
        huy = realm.add(Person(username="huy.pq", roles=["manager"]))
        sign_in(realm, huy)
        User.objects.filter(external_id=huy.sub).update(role="manager", is_break_glass=True)

        response = sign_in(realm, huy)

        assert response.status_code == 403
        assert events("security_alert")[-1].payload["reason"] == "break_glass_account_in_keycloak"
        assert Message.objects.filter(
            user=security_user, subject__contains="break_glass_account_in_keycloak"
        ).exists()


ID_TOKEN_COOKIE = "st_id_token_chat"


def signed_in_browser(realm: FakeKeycloak, person: Person) -> tuple[Client, str]:
    """A browser signed in through Keycloak as `person`, and its access token."""
    browser = Client()
    response = browser.post(
        "/api/auth/oidc/exchange",
        {
            "code": realm.code_for(person),
            "code_verifier": VERIFIER,
            "nonce": "nonce-1",
            "redirect_uri": CALLBACK,
        },
        content_type="application/json",
        headers={"X-Auth-Client": "chat"},
    )
    assert response.status_code == 200
    return browser, response.json()["access"]


def sign_out(browser: Client, redirect_uri: str | None = CALLBACK):
    query = (
        "" if redirect_uri is None else "?" + urlencode({"post_logout_redirect_uri": redirect_uri})
    )
    return browser.post(
        f"/api/auth/logout{query}",
        content_type="application/json",
        headers={"X-Auth-Client": "chat"},
    )


class TestSignOut:
    def test_a_keycloak_outage_still_ends_the_core_api_session(self, realm, monkeypatch):
        browser, access = signed_in_browser(realm, realm.add(lan_person()))

        def unreachable(**_: Any) -> dict[str, Any]:
            raise SignInError(502, SignInRefusal.IDP_UNAVAILABLE, "Keycloak is unreachable")

        monkeypatch.setattr(realm.keycloak, "discovery", unreachable)

        response = sign_out(browser)

        assert response.status_code == 200
        assert response.json() == {"end_session_url": None}
        assert me(access).status_code == 401
        assert response.cookies[ID_TOKEN_COOKIE].value == ""

    def test_an_unregistered_return_address_gets_no_sign_out_address(self, realm):
        browser, _ = signed_in_browser(realm, realm.add(lan_person()))

        response = sign_out(browser, "https://elsewhere.example/auth/callback")

        assert response.json() == {"end_session_url": None}

    def test_a_sign_out_without_a_return_address_gets_none(self, realm):
        browser, _ = signed_in_browser(realm, realm.add(lan_person()))

        assert sign_out(browser, None).json() == {"end_session_url": None}

    def test_a_browser_without_the_id_token_cookie_gets_none(self, realm):
        browser, access = signed_in_browser(realm, realm.add(lan_person()))
        del browser.cookies[ID_TOKEN_COOKIE]

        response = sign_out(browser)

        assert response.json() == {"end_session_url": None}
        assert me(access).status_code == 401

    def test_the_sign_out_address_carries_this_sign_ins_id_token(self, realm):
        lan = realm.add(lan_person())
        browser, _ = signed_in_browser(realm, lan)
        id_token = browser.cookies[ID_TOKEN_COOKIE].value

        url = urlparse(sign_out(browser).json()["end_session_url"])

        assert f"{url.scheme}://{url.netloc}{url.path}" == (
            f"{realm.base}/protocol/openid-connect/logout"
        )
        assert parse_qs(url.query) == {
            "id_token_hint": [id_token],
            "client_id": [settings.OIDC_CLIENT_ID],
            "post_logout_redirect_uri": [CALLBACK],
        }
        assert jwt.decode(id_token, options={"verify_signature": False})["sub"] == lan.sub

    def test_the_id_token_is_only_in_an_http_only_cookie(self, realm):
        lan = realm.add(lan_person())
        browser = Client()
        response = browser.post(
            "/api/auth/oidc/exchange",
            {
                "code": realm.code_for(lan),
                "code_verifier": VERIFIER,
                "nonce": "nonce-1",
                "redirect_uri": CALLBACK,
            },
            content_type="application/json",
            headers={"X-Auth-Client": "chat"},
        )

        cookie = response.cookies[ID_TOKEN_COOKIE]
        assert cookie["httponly"] is True
        assert cookie["path"] == "/api/auth/"
        assert cookie.value not in response.content.decode()

    def test_a_second_sign_out_gets_no_address(self, realm):
        browser, _ = signed_in_browser(realm, realm.add(lan_person()))
        sign_out(browser)

        assert sign_out(browser).json() == {"end_session_url": None}
