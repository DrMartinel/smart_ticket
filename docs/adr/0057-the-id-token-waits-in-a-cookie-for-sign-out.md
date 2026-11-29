# ADR-0057: The ID token waits in an httpOnly cookie for sign-out

**Status:** Accepted (2026-11-29), the owner's decision. **Relaxes a guardrail.**
**Date:** 2026-11-29
**Amends:** F13 BR-F13-01 ("core-api keeps no Keycloak token after the exchange", "no Keycloak token reaches the browser except the one-time code").
**Builds on:** ADR-0029 (core-api's session and its httpOnly refresh cookie), F13 (Keycloak sign-in, back-channel logout)

## Context

Signing out ended core-api's session only. Keycloak's own session stayed
live, so the next "Sign in" signed the same person straight back in without
a password. The fix of 2026-11-29 (`0c7f518a`) sent the browser to
Keycloak's end-session endpoint with `client_id`. Keycloak 26 then asks
"Do you want to log out?", because a request without `id_token_hint` could
come from any page.

OIDC RP-Initiated Logout 1.0 lets the provider skip that question when the
request carries the ID token of the sign-in (`id_token_hint`). BR-F13-01
had core-api drop the ID token once it was verified, so there was none to
send.

Two ways were weighed:

| | Server-side end by `sid` | ID token in a cookie |
|---|---|---|
| BR-F13-01 | Kept | Relaxed |
| Keycloak permission | A client with `manage-users` to delete sessions | None |
| The standard | Keycloak's admin API | OIDC RP-Initiated Logout |
| Browser | No redirect | No redirect: core-api calls Keycloak |

## Decision

1. At `POST /api/auth/oidc/exchange`, core-api sets the verified ID token as
   an httpOnly cookie, `st_id_token_<client>`, on `/api/auth/`, with the
   refresh cookie's `Secure` and `SameSite` and a lifetime of
   `AUTH_SESSION_MAX_HOURS`. The response body never carries it.
2. `POST /api/auth/logout` ends core-api's session as before, then ends the
   Keycloak session itself: a server-to-server POST to the realm's
   `/protocol/openid-connect/logout` on `OIDC_SERVER_URL` with
   `id_token_hint` and `client_id`. It deletes both cookies and answers 200
   `{"idp_signed_out": bool}`, false when the cookie is missing (a local
   break-glass sign-in, or one from before this change) or Keycloak refuses
   or is unreachable. Ending core-api's session never depends on Keycloak.
   The browser never visits Keycloak to sign out, and the token never
   reaches a script.
3. The apps ask "Sign out?" in their own dialog. After a sign-out with
   `idp_signed_out`, they go to `/login?signed_out=1`; without it, they fall
   back to Keycloak's `client_id` sign-out page, with its question.
4. `POST /api/auth/logout-everywhere` deletes the ID-token cookies too.
5. core-api accepts the ID token as nothing but `id_token_hint`: no route
   takes it as a credential.

## Consequences

- The ID token now sits in the browser as an httpOnly cookie, sent only to
  `/api/auth/`. It holds the person's name, email and Keycloak roles.
  Whoever holds it can sign that person out of Keycloak, nothing more.
- Keycloak's ID tokens expire in minutes; the cookie outlives them.
  Keycloak 26 accepts an expired `id_token_hint` (checked 2026-11-29 against
  the dev realm: a hint 20 s past `exp` ended its session, and a
  server-to-server POST with no browser cookie ended the browser's session).
- Keycloak's back-channel logout still ends every core-api sign-in of the
  person (F13 FR-F13-006), as it did with the `client_id` sign-out.
- Tests: `TestSignOut` in `apps/accounts/tests/test_identity.py`.
