"""IMP-38: a refused sign-in on a known account records which account it was.

A locked or disabled account fell to the same branch as an address that does not exist, so the denial row carried no
actor and a burst of attempts against a known address during its lockout looked exactly like noise against addresses that
do not exist. The answer to the caller is unchanged: the account is named in the audit trail, not in the response.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text
from tests.test_api_flow import ORIGIN, env  # noqa: F401  (fixture used as an argument)
from tests.test_foundation_units import NOW

from tracex.modules.identity import service

PASSWORD = "a long password"


def make_account(eng, email: str, password: str = PASSWORD) -> object:  # noqa: ANN001
    with eng.begin() as c:
        return service.register(c, email=email, password=password, display_name=None, username=None,
                                settings=service_settings())


def service_settings():  # noqa: ANN201
    from pydantic import SecretStr

    from tracex.core.settings import Settings

    return Settings(session_secret=SecretStr("s" * 40), allowed_origins=[ORIGIN])


def denial_rows(eng):  # noqa: ANN001, ANN201
    with eng.begin() as c:
        return c.execute(text("SELECT actor_id FROM audit_events WHERE event_type='auth.login' AND outcome='denied' "
                              "ORDER BY occurred_at")).all()


def test_an_attempt_on_a_locked_account_names_it(env):  # noqa: F811
    eng, _store, _login = env
    account = make_account(eng, "locked@x.test")
    with eng.begin() as c:
        c.execute(text("UPDATE accounts SET locked_until=:u WHERE id=:a"),
                  {"u": NOW + timedelta(seconds=600), "a": account})
    client = _client(env)
    answer = client.post("/auth/login", json={"email": "locked@x.test", "password": PASSWORD},
                         headers={"Origin": ORIGIN})
    assert answer.status_code == 401
    rows = denial_rows(eng)
    assert rows and rows[-1].actor_id == account, "the denial row does not say which account was tried"


def test_an_attempt_on_an_address_that_does_not_exist_names_nobody(env):  # noqa: F811
    eng, _store, _login = env
    client = _client(env)
    answer = client.post("/auth/login", json={"email": "nobody@x.test", "password": PASSWORD},
                         headers={"Origin": ORIGIN})
    assert answer.status_code == 401
    rows = denial_rows(eng)
    assert rows and rows[-1].actor_id is None


def _client(flow):  # noqa: ANN001, ANN202
    """A client on the fixture's app, without a session: these are the pre-session routes."""
    _eng, _store, login = flow
    client, _headers = login("audit-actor")
    client.cookies.clear()
    return client
