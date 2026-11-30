"""Automation principals: created with their own user and a custom role granted through F14,
their permissions changed, tokens issued, and suspended, resumed or revoked, each with a reason
(F18 UC-F18-03, BR-F18-10)."""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.domain.data import ScopeKind
from apps.accounts.models import Assignment, RolePermission, User, UserRole
from apps.accounts.services.grants import GrantRequest, grants
from apps.accounts.services.roles import RoleDraft, roles
from apps.audit.models import AuditLog
from apps.automation.domain.errors import AutomationError
from apps.automation.domain.vocabulary import (
    GRANTABLE,
    AutomationRefusal,
    PrincipalState,
    TokenState,
)
from apps.automation.models import AutomationPrincipal, AutomationToken

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
TOKEN_PREFIX = "sta_"


def token_hash(secret: str) -> str:
    """The SHA-256 a token is stored and looked up by."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IssuedToken:
    """A new token and its secret, shown once."""

    token: AutomationToken
    secret: str


@dataclass(frozen=True)
class PrincipalView:
    """A principal as the admin page shows it."""

    id: uuid.UUID
    name: str
    description: str
    state: str
    username: str
    permissions: list[str]
    token_prefix: str | None
    token_last_used_at: datetime | None
    created_at: datetime


class AutomationPrincipals:
    """Creates and changes automation principals."""

    def views(self) -> list[PrincipalView]:
        """Every principal with what it holds and its active token."""
        principals = list(AutomationPrincipal.objects.select_related("user"))
        held: dict[str, list[str]] = {}
        for urn, permission in RolePermission.objects.filter(
            role__urn__in=[p.role_urn for p in principals]
        ).values_list("role__urn", "permission_urn"):
            held.setdefault(urn, []).append(permission)
        tokens = {
            t.principal_id: t
            for t in AutomationToken.objects.filter(
                principal__in=principals, state=TokenState.ACTIVE.value
            )
        }
        return [
            PrincipalView(
                id=p.id,
                name=p.name,
                description=p.description,
                state=p.state,
                username=p.user.username,
                permissions=sorted(held.get(p.role_urn, [])),
                token_prefix=tokens[p.id].prefix if p.id in tokens else None,
                token_last_used_at=tokens[p.id].last_used_at if p.id in tokens else None,
                created_at=p.created_at,
            )
            for p in principals
        ]

    def view(self, principal_id: uuid.UUID) -> PrincipalView:
        """One principal as the admin page shows it."""
        return next(v for v in self.views() if v.id == principal_id)

    def create(
        self, actor: User, *, name: str, description: str, permissions: list[str], reason: str
    ) -> AutomationPrincipal:
        """A principal named `name` holding `permissions` everywhere."""
        reason = self.reason_of(reason)
        name = name.strip()
        if not NAME.match(name):
            raise AutomationError(
                422,
                AutomationRefusal.PRINCIPAL_NAME_INVALID,
                "a name is 2 to 49 lower-case letters, digits or dashes",
            )
        held = self.grantable(permissions)
        with transaction.atomic():
            if AutomationPrincipal.objects.filter(name=name).exists():
                raise AutomationError(
                    409, AutomationRefusal.PRINCIPAL_NAME_TAKEN, f"{name} is taken"
                )
            user = User.objects.create_user(
                username=f"automation-{name}",
                password=None,
                email="",
                role=UserRole.AUTOMATION.value,
            )
            role = roles.create(
                actor,
                RoleDraft(
                    name=f"Automation {name}",
                    description=f"The grants of automation principal {name}",
                    permissions=held,
                    reason=reason,
                ),
            )
            grants.grant(
                actor,
                GrantRequest(
                    username=user.username,
                    role_urn=role.urn,
                    scope_kind=ScopeKind.GLOBAL,
                    scope_ref=None,
                    reason=reason,
                ),
            )
            principal = AutomationPrincipal.objects.create(
                name=name,
                description=description.strip(),
                user=user,
                role_urn=role.urn,
                created_by=actor,
                change_reason=reason,
            )
            self.audit("automation_principal_created", actor, principal, reason, permissions=held)
        return principal

    def set_permissions(
        self, actor: User, principal_id: uuid.UUID, permissions: list[str], reason: str
    ) -> AutomationPrincipal:
        """Replaces what the principal holds."""
        reason = self.reason_of(reason)
        held = self.grantable(permissions)
        with transaction.atomic():
            principal = self.locked(principal_id)
            self.check_not_revoked(principal)
            roles.update(
                actor,
                principal.role_urn,
                RoleDraft(name=None, description=None, permissions=held, reason=reason),
            )
            Access.forget(principal.user)
            self.audit("automation_principal_granted", actor, principal, reason, permissions=held)
        return principal

    def issue_token(self, actor: User, principal_id: uuid.UUID, reason: str) -> IssuedToken:
        """A new token for the principal; its earlier one stops working."""
        reason = self.reason_of(reason)
        secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
        with transaction.atomic():
            principal = self.locked(principal_id)
            self.check_not_revoked(principal)
            principal.tokens.filter(state=TokenState.ACTIVE.value).update(
                state=TokenState.REVOKED.value, revoked_at=timezone.now()
            )
            token = AutomationToken.objects.create(
                principal=principal,
                token_hash=token_hash(secret),
                prefix=secret[:12],
                issued_by=actor,
            )
            self.audit("automation_token_issued", actor, principal, reason, prefix=token.prefix)
        return IssuedToken(token, secret)

    def suspend(self, actor: User, principal_id: uuid.UUID, reason: str) -> AutomationPrincipal:
        """Stops the principal's tokens working until it is resumed."""
        return self.change_state(actor, principal_id, PrincipalState.SUSPENDED, reason)

    def resume(self, actor: User, principal_id: uuid.UUID, reason: str) -> AutomationPrincipal:
        """Lets a suspended principal's active token work again."""
        return self.change_state(actor, principal_id, PrincipalState.ACTIVE, reason)

    def revoke(self, actor: User, principal_id: uuid.UUID, reason: str) -> AutomationPrincipal:
        """Ends the principal for good: its tokens, its grants and its user."""
        reason = self.reason_of(reason)
        with transaction.atomic():
            principal = self.locked(principal_id)
            self.check_not_revoked(principal)
            principal.tokens.filter(state=TokenState.ACTIVE.value).update(
                state=TokenState.REVOKED.value, revoked_at=timezone.now()
            )
            for assignment in Assignment.objects.active().filter(user=principal.user):
                grants.end(actor, assignment.id, reason)
            principal.user.is_active = False
            principal.user.save(update_fields=["is_active"])
            principal.state = PrincipalState.REVOKED.value
            principal.change_reason = reason
            principal.save(update_fields=["state", "change_reason", "updated_at"])
            self.audit("automation_principal_revoked", actor, principal, reason)
        return principal

    # ── checks ──

    def change_state(
        self, actor: User, principal_id: uuid.UUID, state: PrincipalState, reason: str
    ) -> AutomationPrincipal:
        reason = self.reason_of(reason)
        with transaction.atomic():
            principal = self.locked(principal_id)
            self.check_not_revoked(principal)
            principal.state = state.value
            principal.change_reason = reason
            principal.save(update_fields=["state", "change_reason", "updated_at"])
            self.audit(f"automation_principal_{state.value}", actor, principal, reason)
        return principal

    def grantable(self, permissions: list[str]) -> list[str]:
        """`permissions` as URNs, refusing any outside the automation-grantable set
        (BR-F18-04)."""
        known = {p.value: p for p in Permission}
        outside = sorted(p for p in permissions if p not in known or known[p] not in GRANTABLE)
        if outside:
            raise AutomationError(
                422,
                AutomationRefusal.PERMISSION_NOT_GRANTABLE,
                "an automation principal holds only the automation-grantable permissions",
                {"permissions": outside, "grantable": sorted(p.value for p in GRANTABLE)},
            )
        return sorted(set(permissions))

    def check_not_revoked(self, principal: AutomationPrincipal) -> None:
        if principal.state == PrincipalState.REVOKED.value:
            raise AutomationError(
                409, AutomationRefusal.PRINCIPAL_REVOKED, f"{principal.name} is revoked"
            )

    def reason_of(self, given: str | None) -> str:
        reason = (given or "").strip()
        if not reason:
            raise AutomationError(
                422, AutomationRefusal.REASON_REQUIRED, "say why the automation principal changes"
            )
        return reason

    def locked(self, principal_id: uuid.UUID) -> AutomationPrincipal:
        principal = (
            AutomationPrincipal.objects.select_for_update()
            .select_related("user")
            .filter(pk=principal_id)
            .first()
        )
        if principal is None:
            raise AutomationError(
                404,
                AutomationRefusal.PRINCIPAL_NOT_FOUND,
                f"no automation principal {principal_id}",
            )
        return principal

    def audit(
        self, event: str, actor: User, principal: AutomationPrincipal, reason: str, **extra: object
    ) -> None:
        AuditLog.objects.record(
            event,
            actor_type="human",
            actor_id=actor.id,
            payload={
                "principal": str(principal.id),
                "name": principal.name,
                "reason": reason,
                **extra,
            },
        )


automation_principals = AutomationPrincipals()
