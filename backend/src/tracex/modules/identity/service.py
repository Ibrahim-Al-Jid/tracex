"""The identity domain: registering an account, signing in, and resetting a password (ADR-015).

The route module above this one owns HTTP: it checks the Origin header, spends a rate-limit token, sets the session
cookie and turns these outcomes into responses. Who may sign in, what a failed attempt costs the account, and when a
reset token is spent live here, so a test, a future CLI and the API all read the same rules.

Every function here writes inside the caller's transaction. Nothing opens one of its own and nothing commits. That is
what makes sign-in work: the failure counter and the lockout are written in the same transaction that decides the
login, and the caller commits even when the answer is no, because an attempt that rolled back would leave the counter
at zero and the lockout unreachable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from tracex.core.constraints import unique_violation
from tracex.core.errors import Conflict, Unprocessable
from tracex.core.settings import Settings
from tracex.modules.identity import passwords, reset, sessions
from tracex.security import audit


@dataclass(frozen=True)
class SignIn:
    """What a sign-in decided: the session token when it succeeded, and who to blame in the denial audit when it did not."""

    token: str | None
    account_id: Any | None
    failure_actor: Any | None


def check_password(password: str, settings: Settings) -> None:
    """The password policy. Checked before anything is hashed, stored, or spent: a token is not used up by a password
    the policy already refused."""
    if not settings.password_min_length <= len(password) <= settings.password_max_length:
        raise Unprocessable(
            f"Password must be {settings.password_min_length} to {settings.password_max_length} characters.",
            code="weak_password")


def normalise_email(email: str) -> str:
    """The address an account is keyed by. Case and surrounding space do not make a second account."""
    address = passwords.normalise_email(email)
    if address is None:
        raise Unprocessable("Email address is not valid.", code="invalid_email")
    return address


def normalise_username(value: str) -> str:
    username = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", username):
        raise Unprocessable("Use 3–32 letters, numbers, periods, dashes or underscores.", code="invalid_username")
    return username


def change_profile(conn: Connection, account_id: Any, name: str, username: str) -> None:
    try:
        conn.execute(text("UPDATE accounts SET display_name=:n, username=:u WHERE id=:a"),
                     {"a": account_id, "n": name.strip() or None, "u": normalise_username(username)})
    except IntegrityError as exc:
        if unique_violation(exc) == "uq_accounts_username":
            raise Conflict("That username is already in use.", code="username_taken") from None
        raise


def register(conn: Connection, *, email: str, password: str, display_name: str | None, settings: Settings,
             username: str | None = None) -> Any:
    """Create an active account, or raise ``Conflict`` when the address is taken. Audited in the same transaction."""
    address = normalise_email(email)
    check_password(password, settings)
    pw_hash = passwords.hash_password(password)
    handle = normalise_username(username) if username is not None else None
    try:
        row = conn.execute(
            text("INSERT INTO accounts(email,password_hash,display_name,username) VALUES (:e,:h,:d,:u) "
                 "ON CONFLICT (email) DO NOTHING RETURNING id"),
            {"e": address, "h": pw_hash, "d": (display_name or "").strip() or None, "u": handle}).first()
    except IntegrityError as exc:
        if unique_violation(exc) == "uq_accounts_username":
            raise Conflict("That username is already in use.", code="username_taken") from None
        raise
    if row is None:
        raise Conflict("An account with this email already exists.", code="email_taken")
    audit.record(conn, event_type="auth.register", outcome="allowed", actor_id=row.id)
    return row.id


def sign_in(conn: Connection, *, email: str, password: str, now: datetime, settings: Settings,
            current_token: str | None) -> SignIn:
    """Decide one sign-in and write what it costs.

    The row is locked for the length of the transaction so two attempts cannot both read the same failure count and
    both write it back. A refusal still writes: the counter goes up, and at the threshold the account is locked. A
    success clears the counter, rotates the session that made the request (the browser signing in again does not keep its
    old token, and its previous session is revoked) and records the audit entry. Sessions on the account's other devices
    are left alone: signing in on a phone does not sign the laptop out. Nothing here decides whether the request may be
    attempted at all: the caller's rate limiter has already run.
    """
    value = email.strip().lower()
    if "@" in value:
        acc = conn.execute(text("SELECT id,password_hash,status,locked_until FROM accounts WHERE email=:value FOR UPDATE"),
                           {"value": passwords.normalise_email(value) or ""}).first()
    else:
        acc = conn.execute(text("SELECT id,password_hash,status,locked_until FROM accounts WHERE username=:value FOR UPDATE"),
                           {"value": value}).first()
    ok = passwords.verify_password(acc.password_hash if acc else None, password)
    locked = bool(acc and acc.locked_until and acc.locked_until > now)
    if acc and ok and not locked and acc.status == "active":
        if passwords.needs_rehash(acc.password_hash):
            conn.execute(text("UPDATE accounts SET password_hash=:h WHERE id=:a"),
                         {"h": passwords.hash_password(password), "a": acc.id})
        conn.execute(text("UPDATE accounts SET failed_login_count=0, locked_until=NULL WHERE id=:a"), {"a": acc.id})
        old = sessions.resolve(conn, current_token, now)
        if old is not None:
            sessions.revoke(conn, old.token_hash, now)
        token = sessions.create_session(conn, acc.id, now, settings.session_ttl_seconds)
        audit.record(conn, event_type="auth.login", outcome="allowed", actor_id=acc.id)
        return SignIn(token=token, account_id=acc.id, failure_actor=None)
    if acc and not locked and acc.status == "active":
        n = conn.execute(
            text("UPDATE accounts SET failed_login_count = failed_login_count + 1 WHERE id=:a RETURNING failed_login_count"),
            {"a": acc.id}).scalar_one()
        if n >= settings.lockout_threshold:
            conn.execute(text("UPDATE accounts SET failed_login_count=0, locked_until=:u WHERE id=:a"),
                         {"u": now + timedelta(seconds=settings.lockout_seconds), "a": acc.id})
            audit.record(conn, event_type="auth.lockout", outcome="denied", actor_id=acc.id)
        return SignIn(token=None, account_id=None, failure_actor=acc.id)
    # A locked or disabled account is known: only the outcome is refused. Naming it here is what makes a burst of
    # attempts during a lockout visible as a probe of that account rather than as noise against addresses that do not
    # exist, and it says nothing to the caller, who gets the same answer either way (IMP-38).
    return SignIn(token=None, account_id=None, failure_actor=acc.id if acc is not None else None)


def request_reset(conn: Connection, *, email: str, now: datetime,
                  settings: Settings) -> tuple[str | None, str | None]:
    """Issue a reset token for an active account and return ``(address, token)``, or ``(None, None)``.

    An unknown address, a disabled account and a malformed one all take this path without writing, which is what lets
    the route answer the same way in each case.
    """
    address = passwords.normalise_email(email)
    if not address:
        return None, None
    acc = conn.execute(text("SELECT id FROM accounts WHERE email=:e AND status='active'"), {"e": address}).first()
    if acc is None:
        return None, None
    token = reset.issue(conn, acc.id, now, settings.reset_token_ttl_seconds)
    audit.record(conn, event_type="auth.reset_requested", outcome="allowed", actor_id=acc.id)
    return address, token


def confirm_reset(conn: Connection, *, token: str, new_password: str, now: datetime, settings: Settings) -> Any | None:
    """Set a new password for the account a token names, or return ``None`` when the token is unknown, used or expired.

    The policy runs first: a password it refuses must not spend the token, or a user who mistypes one character is left
    asking for a new link. The token is consumed by a single conditional update, so two confirmations of one token
    cannot both set a password.
    """
    check_password(new_password, settings)
    pw_hash = passwords.hash_password(new_password)
    account_id = reset.consume(conn, token, now)
    if account_id is None:
        return None
    row = conn.execute(
        text("UPDATE accounts SET password_hash=:h, failed_login_count=0, locked_until=NULL "
             "WHERE id=:a AND status='active' RETURNING id"),
        {"h": pw_hash, "a": account_id}).first()
    if row is None:
        return None
    sessions.revoke_all_for_account(conn, account_id, now)
    audit.record(conn, event_type="auth.password_reset", outcome="allowed", actor_id=account_id)
    return account_id
