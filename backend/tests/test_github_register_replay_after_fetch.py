"""The replay after the GitHub fetch: a retry that passed the first replay check before the first request stored.

The register route reads the key, asks GitHub with no transaction open, then takes the key again (ERR-24). A retry
that starts after the first request has stored answers at the first check. This test pins the other overlap: both
requests pass the first check before either one stores, so the later one has already asked GitHub by the time the
first one writes, and its answer has to be the stored response rather than a second write.

The ordering is fixed by a barrier inside the stubbed fetch, which cannot release until both requests are inside it,
and by an event the store sets when it first runs. Nothing here depends on a sleep or on which thread wins a race:
whichever request enters the fetch second is the one that waits for the store, and only the other one can store.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.github_intake import service as github_service
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

REPOS = [Repository(1, "acme/web", True, "main")]
KEY = "replay-after-fetch-1"
TIMEOUT = 20.0


@pytest.fixture()
def world(migrated_url, tmp_path):  # noqa: ANN001
    """An app on a real database, with a stub GitHub and one signed-in account."""
    eng = make_engine(migrated_url)
    stub = StubGitHubClient({"111": REPOS}, account=("acme", "User"))
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"),
                     github=stub)
    with eng.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('replay@t.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, NOW, 3600)

    def client() -> KeyedClient:
        cl = KeyedClient(app, base_url=ORIGIN, raise_server_exceptions=False)
        cl.cookies.set(COOKIE_NAME, token)
        return cl

    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}
    yield eng, stub, client, headers
    eng.dispose()


def test_the_late_retry_replays_the_stored_response_after_both_asked_github(world, monkeypatch):  # noqa: ANN001
    eng, stub, client, headers = world
    both_in_the_fetch = threading.Barrier(2, timeout=TIMEOUT)
    first_store = threading.Event()
    store_calls: list[tuple[str, str]] = []
    order_lock = threading.Lock()
    arrivals: list[int] = []
    real_fetch = stub.get_installation
    real_store = github_service.store_installation

    def gated_fetch(installation_id: str) -> Any:  # noqa: ANN401
        with order_lock:
            arrivals.append(1)
            position = len(arrivals)
        # Neither request can leave the fetch until both are inside it, so both have already read the key and found
        # nothing stored: the first replay check cannot answer either of them.
        both_in_the_fetch.wait()
        if position == 2:
            assert first_store.wait(TIMEOUT), "the first request never stored its answer"
        return real_fetch(installation_id)

    def watched_store(conn, account_id, installation_id, found):  # noqa: ANN001, ANN202
        # Counted before the call, so a second attempt that the transaction later rolls back is still visible here.
        store_calls.append((str(account_id), installation_id))
        row = real_store(conn, account_id, installation_id, found)
        first_store.set()
        return row

    monkeypatch.setattr(stub, "get_installation", gated_fetch)
    monkeypatch.setattr(github_service, "store_installation", watched_store)

    responses: dict[str, Any] = {}

    def call(name: str) -> None:
        responses[name] = client().post("/v1/github/installations", json={"installation_id": "111"},
                                        headers={**headers, "Idempotency-Key": KEY})

    first = threading.Thread(target=call, args=("first",), name="first")
    second = threading.Thread(target=call, args=("second",), name="second")
    first.start()
    second.start()
    for thread in (first, second):
        thread.join(TIMEOUT)
        assert not thread.is_alive(), "a request did not finish"

    bodies = [responses["first"], responses["second"]]
    for response in bodies:
        assert response.status_code == 201, response.text
    replayed = [r for r in bodies if r.headers.get("Idempotency-Replayed") == "true"]
    assert len(replayed) == 1, "exactly one of the two requests is the replay"
    stored_answer = [r for r in bodies if r.headers.get("Idempotency-Replayed") != "true"][0]
    # Compared by value, not by bytes: the stored body is the dict the writer returned, so its key order is the
    # writer's, while the first response is serialised from the response model. The values, including the timestamp
    # and its offset, are identical; making the bytes identical would take a route change that re-serialises the
    # stored body through the response model on replay, which is outside this test.
    assert replayed[0].json() == stored_answer.json(), "the replay answered different values from the stored response"

    # The row counts alone cannot tell one write from a second attempt that was rolled back, so the attempt itself is
    # counted: the invariant is one call to the writer, not one surviving row.
    assert len(store_calls) == 1, f"store_installation was called {len(store_calls)} times: {store_calls}"

    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM github_connections")).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM idempotency_records "
                              "WHERE action='github_connection.register'")).scalar_one() == 1
