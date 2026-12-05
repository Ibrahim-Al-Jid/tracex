# ADR-015: Email and password authentication (deviation from the Blueprint)

Status: accepted. Decided by the product owner on 2026-12-01. This is a deliberate deviation from Blueprint ADR-008 (backend-owned OIDC session, Auth0 as the candidate provider).

## Context
The product owner does not want Google or any external identity provider. The Blueprint chose OIDC so that a specialist provider holds credentials, resets and breach handling.

## Decision
Accounts sign in with an email address and a password stored by TraceX.
- Passwords are hashed with argon2id (argon2-cffi defaults). Only the encoded hash is stored. Length 12 to 128 characters, no composition rules.
- Sign-in failures are counted per account. 5 failures lock the account for 15 minutes. The answer is the same generic 401 for a wrong password, an unknown email and a locked account, and an unknown email is verified against a dummy hash so timing does not tell them apart.
- Every successful sign-in issues a new session and revokes the one presented with the request (rotation).
- The session cookie, CSRF token and Origin checks from ADR-008 are unchanged. Pre-session POSTs (register, login, reset) require an allowed Origin and are rate limited per client address.
- Password reset: `POST /auth/password-reset/request` always answers 202. A token (32 random bytes, only its SHA-256 stored, 30 minutes, single use) is created for an active account and passed to a `ResetDelivery` interface. `POST /auth/password-reset/confirm` consumes the token, sets the new hash, clears the lock and revokes every session of the account. A newer request invalidates older tokens.
- Reset tokens and passwords are never logged, audited or returned.
- Migration 0003 replaces `accounts.issuer/subject` with `email`, `password_hash`, `failed_login_count`, `locked_until` and adds `password_reset_tokens`. Accounts that existed before get a placeholder email and cannot sign in until a reset sets a password.

## Cost, stated plainly
TraceX now owns credential security. That means: a database leak exposes password hashes (argon2id slows cracking, it does not stop it); we are responsible for reset-flow correctness, enumeration resistance, lockout policy and future breach response; users who reuse passwords are exposed to credential stuffing; there is no multi-factor sign-in.

## Known gaps in this decision
- **Noted 2026-12-05:** the environment setting now defaults to `production` and an unknown value refuses startup (a `Literal` in `core/settings.py`, `test_settings_environment.py`). The decision above is unchanged; what changed is that "misspelled" no longer means "not development, reset token discarded" but "the app does not start". Compose and CI set `development` explicitly.
- **Superseded 2026-12-01 by ADR-021:** reset links now go out over SMTP, and the app refuses to start outside development without a relay. The original gap, kept for the record: **password reset has no production delivery channel.** No email or messaging channel exists and no provider is chosen. The token flow is built and tested with a capturing fake. Default delivery (the product owner's call on 2026-12-01, he can overrule it): when `TRACEX_ENVIRONMENT` is exactly `development` the token is written to the server log as a WARNING marked DEV ONLY only when `TRACEX_DEV_LOG_RESET_TOKEN` is set (off by default; without it the log line names the account and omits the token); in any other environment (including unset or misspelled values that are not "development") the token is discarded and nobody can complete a reset. Production needs a real delivery channel before launch.
- No email verification: anyone can register any address.
- Registration answers 409 for an existing email, so registration reveals which emails have accounts. Login and reset do not.
- Per-account lockout lets someone lock a known address out for 15 minutes at a time (denial of service). Per-address rate limiting is shared through PostgreSQL since 2026-12-02 (ADR-016).
- No MFA, no breached-password check, no password change screen while signed in, no reset screen in the web app (the web form can request a reset, which cannot be delivered).

## Consequences
The Blueprint's OIDC contract (`/auth/login` GET and `/auth/callback`) is gone. `/auth/login` is now POST with a JSON body. The OIDC client, its tests and its settings were removed. Switching back to a provider later means a new ADR and a migration.
