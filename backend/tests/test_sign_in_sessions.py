"""ERR-30: a sign-in rotates the session that made it and leaves the account's other sessions alone.

The docstring used to say an earlier session never survives a new login. The code revokes only the session the request
presented, so a person signed in on a laptop and a phone stays signed in on both, and signing in again on one of them
replaces only that one. That is the behaviour this deployment keeps; this pins it so a future change is a decision rather
than an accident.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import SecretStr

from tracex.core.settings import Settings
from tracex.modules.identity import service, sessions

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def settings() -> Settings:
    return Settings(session_secret=SecretStr("s" * 40), allowed_origins=["https://localhost"])


def test_signing_in_rotates_this_session_and_leaves_the_others_alive(engine):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        account = service.register(c, email="two@devices.test", password="a long password", display_name=None,
                                   username=None, settings=settings())
        laptop = sessions.create_session(c, account, NOW, 3600)
        phone = sessions.create_session(c, account, NOW, 3600)
    with engine.begin() as c:
        outcome = service.sign_in(c, email="two@devices.test", password="a long password", now=NOW + timedelta(minutes=1),
                                  settings=settings(), current_token=laptop)
    assert outcome.token is not None
    with engine.begin() as c:
        assert sessions.resolve(c, laptop, NOW + timedelta(minutes=2)) is None, "the session that signed in survived"
        assert sessions.resolve(c, phone, NOW + timedelta(minutes=2)) is not None, "another device was signed out"
        assert sessions.resolve(c, outcome.token, NOW + timedelta(minutes=2)) is not None
