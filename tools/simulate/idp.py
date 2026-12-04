"""The company directory: IT creates people's Keycloak accounts before HR's import links them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class DirectoryAccount:
    """A company sign-in account as IT creates it."""

    username: str
    first_name: str
    last_name: str
    password: str
    id: str = ""
    email_domain: str = "congty.vn"

    @property
    def email(self) -> str:
        return f"{self.username}@{self.email_domain}"


class Directory:
    """Keycloak's admin API, signed in as the bootstrap admin of the local realm."""

    def __init__(self, server: str, realm: str, admin_user: str, admin_password: str) -> None:
        self.server = server.rstrip("/")
        self.realm = realm
        self.admin = (admin_user, admin_password)
        self.http = httpx.Client(base_url=f"{self.server}/admin/realms/{realm}", timeout=15.0)
        self.sign_in()

    def sign_in(self) -> None:
        """Takes a fresh admin token from the master realm."""
        token = httpx.post(
            f"{self.server}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self.admin[0],
                "password": self.admin[1],
            },
            timeout=15.0,
        )
        token.raise_for_status()
        self.http.headers["Authorization"] = f"Bearer {token.json()['access_token']}"

    def call(self, method: str, path: str, **kw: Any) -> httpx.Response:
        """One admin request, signing in again once when the token has expired."""
        response = self.http.request(method, path, **kw)
        if response.status_code == 401:
            self.sign_in()
            response = self.http.request(method, path, **kw)
        return response

    def ensure(self, account: DirectoryAccount) -> bool:
        """Creates the account with its id, or resets its password; False when it already existed.

        An account under another id is recreated, through the partial import that keeps an id.
        """
        existing = self.id_of(account.username)
        if existing and existing == (account.id or existing):
            reset = self.call(
                "PUT",
                f"/users/{existing}/reset-password",
                json={"type": "password", "value": account.password, "temporary": False},
            )
            reset.raise_for_status()
            return False
        if existing:
            self.call("DELETE", f"/users/{existing}").raise_for_status()
        user = {
            **({"id": account.id} if account.id else {}),
            "username": account.username,
            "email": account.email,
            "firstName": account.first_name,
            "lastName": account.last_name,
            "enabled": True,
            "emailVerified": True,
            "requiredActions": [],
            "credentials": [{"type": "password", "value": account.password, "temporary": False}],
        }
        if account.id:
            created = self.call(
                "POST", "/partialImport", json={"ifResourceExists": "FAIL", "users": [user]}
            )
        else:
            created = self.call("POST", "/users", json=user)
        created.raise_for_status()
        return True

    def id_of(self, username: str) -> str:
        """The account's Keycloak id."""
        found = self.call("GET", "/users", params={"username": username, "exact": "true"})
        found.raise_for_status()
        return str(found.json()[0]["id"]) if found.json() else ""
