"""Password reset tokens. Only the SHA-256 of a token is stored; a token is single use and expires.

Delivery goes through SMTP (ADR-021). Development without SMTP can write the token to the server log instead, only
when TRACEX_DEV_LOG_RESET_TOKEN is set (it is off by default, and the log then names the address only); any other
environment without SMTP refuses to start. Outside development the token is never logged.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr
from typing import Protocol
from urllib.parse import quote

from sqlalchemy import Connection, text

from tracex.core.ids import new_token
from tracex.core.settings import Settings
from tracex.security.session_policy import hash_token


class ResetDelivery(Protocol):
    def deliver(self, email: str, token: str) -> None: ...


class NullResetDelivery:
    """Placeholder: discards the token. A real channel must replace it before password reset can work for users."""

    def deliver(self, email: str, token: str) -> None:
        return None


class DevLogResetDelivery:
    """DEVELOPMENT ONLY: can write the token to the server log so a developer can finish a reset without a relay.

    The token is a live credential for the account, so it is logged only when ``include_token`` is set, which the
    deployment does by setting ``TRACEX_DEV_LOG_RESET_TOKEN`` to a true value (off unless set). Otherwise the log says that
    a reset was requested for the address and that the token was not logged. Never selected unless TRACEX_ENVIRONMENT is
    exactly "development". Production needs a real delivery channel (known gaps)."""

    def __init__(self, include_token: bool = False) -> None:
        self.include_token = include_token

    def deliver(self, email: str, token: str) -> None:
        log = logging.getLogger("tracex.dev")
        if self.include_token:
            log.warning("DEV ONLY password reset token for %s: %s", email, token)
        else:
            log.warning("DEV ONLY password reset requested for %s; the token is not logged (set TRACEX_DEV_LOG_RESET_TOKEN=true "
                        "to log it in development)", email)


class SmtpResetDelivery:
    """Sends the reset link through an SMTP relay. Only the link carries the token; the body never repeats it."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def link(self, token: str) -> str:
        sep = "&" if "?" in self.settings.reset_link_base else "?"
        return f"{self.settings.reset_link_base}{sep}token={quote(token, safe='')}"

    def message(self, email: str, token: str) -> EmailMessage:
        s = self.settings
        minutes = max(1, s.reset_token_ttl_seconds // 60)
        msg = EmailMessage()
        msg["From"] = formataddr((s.mail_from_name, s.mail_from))
        msg["To"] = email
        msg["Subject"] = "Reset your TraceX password"
        msg.set_content(
            f"Use this link within {minutes} minutes to set a new password:\n\n{self.link(token)}\n\n"
            "If you did not ask for this, ignore this message and your password stays as it is.\n"
        )
        return msg

    def deliver(self, email: str, token: str) -> None:
        s = self.settings
        smtp: smtplib.SMTP = (
            smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
            if s.smtp_ssl else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        )
        with smtp:
            if s.smtp_starttls and not s.smtp_ssl:
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(self.message(email, token))


def delivery_from_settings(settings: Settings) -> ResetDelivery:
    """SMTP when configured; the development log channel when the environment is exactly "development"; otherwise refuse."""
    if settings.smtp_host:
        return SmtpResetDelivery(settings)
    if settings.environment == "development":
        return DevLogResetDelivery(include_token=settings.dev_log_reset_token)
    raise RuntimeError(
        "TRACEX_SMTP_HOST is required outside development: password reset has no delivery channel, "
        "and starting without one would silently discard reset links."
    )


def issue(conn: Connection, account_id: uuid.UUID, now: datetime, ttl_seconds: int) -> str:
    conn.execute(text("UPDATE password_reset_tokens SET used_at=:n WHERE account_id=:a AND used_at IS NULL"), {"n": now, "a": account_id})
    token = new_token(32)
    conn.execute(
        text("INSERT INTO password_reset_tokens(account_id, token_hash, expires_at) VALUES (:a,:h,:e)"),
        {"a": account_id, "h": hash_token(token), "e": now + timedelta(seconds=ttl_seconds)},
    )
    return token


def consume(conn: Connection, token: str, now: datetime) -> uuid.UUID | None:
    """Atomically marks the token used. Returns the account id, or None for an unknown, used or expired token."""
    if not token or len(token) > 200:
        return None
    row = conn.execute(
        text("UPDATE password_reset_tokens SET used_at=:n WHERE token_hash=:h AND used_at IS NULL "
             "AND expires_at > :n RETURNING account_id"),
        {"n": now, "h": hash_token(token)},
    ).first()
    return row.account_id if row else None
