"""UNC-09: what a trusted proxy that sends no X-Forwarded-For does to the bucket key.

The header is believed only when the socket peer is one of ``trusted_proxies``. When the peer is trusted and the header
is empty there is no caller address to key on, and the function falls back to the peer, which is the proxy. That is the
fail-closed direction: no caller can choose its own key, and no caller can name somebody else's address. The cost is
that every caller behind such a proxy shares one bucket, so one caller can spend the limit for all of them. The shipped
nginx sets the header, so the compose stack is not in this case; another proxy might be.

These tests pin both halves through the route, reading ``rate_limit_buckets`` rather than the response, which is what
the item asks for.
"""

from __future__ import annotations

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
from tracex.security.rate_limit import client_key

PROXY = "10.0.0.5"


@pytest.fixture()
def proxied(migrated_url, tmp_path):  # noqa: ANN001
    """An app that trusts 10.0.0.0/8, and a client whose socket peer is the proxy."""
    eng = make_engine(migrated_url)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec",
                        trusted_proxies=["10.0.0.0/8"])
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"))

    def client() -> KeyedClient:
        return KeyedClient(app, base_url=ORIGIN, client=(PROXY, 50000))

    yield eng, client
    eng.dispose()


def _buckets(eng: Any) -> list[tuple[str, str]]:
    with eng.connect() as c:
        return [(row.action, row.bucket_key) for row in
                c.execute(text("SELECT action, bucket_key FROM rate_limit_buckets ORDER BY bucket_key"))]


def test_a_trusted_proxy_that_sends_no_header_puts_every_caller_on_one_bucket(proxied):  # noqa: ANN001
    eng, client = proxied
    cl = client()
    for identifier in ("first@t.test", "second@t.test"):
        assert cl.post("/auth/login", json={"email": identifier, "password": "not-the-password"},
                       headers={"Origin": ORIGIN}).status_code == 401
    buckets = _buckets(eng)
    assert buckets == [("login", PROXY)], f"callers behind the proxy were not keyed on the proxy: {buckets}"


def test_a_trusted_proxy_that_sends_the_header_keys_each_caller_separately(proxied):  # noqa: ANN001
    eng, client = proxied
    cl = client()
    for address in ("203.0.113.9", "203.0.113.10"):
        assert cl.post("/auth/login", json={"email": "someone@t.test", "password": "not-the-password"},
                       headers={"Origin": ORIGIN, "X-Forwarded-For": address}).status_code == 401
    buckets = _buckets(eng)
    assert sorted(key for _, key in buckets) == ["203.0.113.10", "203.0.113.9"], buckets


def test_the_fallback_is_the_peer_and_never_a_header_value_when_the_peer_is_not_trusted() -> None:
    """An untrusted peer cannot choose its bucket: the header it sends is ignored and the peer is the key."""
    class Request:
        client = type("Client", (), {"host": "198.51.100.7"})()
        headers = {"x-forwarded-for": "203.0.113.9"}

    assert client_key(Request(), trusted_proxies=["10.0.0.0/8"]) == "198.51.100.7"


def test_an_unreadable_chain_falls_back_to_the_peer() -> None:
    class Request:
        client = type("Client", (), {"host": PROXY})()
        headers = {"x-forwarded-for": "not-an-address"}

    assert client_key(Request(), trusted_proxies=["10.0.0.0/8"]) == PROXY
