"""Buckets are keyed on the caller, not on the nginx proxy in front of it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tracex.core.errors import QuotaExceeded
from tracex.security.rate_limit import RateLimiter, client_key


def _request(headers: dict[str, str], host: str | None = "10.0.0.1"):
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host) if host else None)


def test_client_key_prefers_the_forwarded_client() -> None:
    assert client_key(_request({"x-forwarded-for": "203.0.113.9, 10.0.0.1"})) == "203.0.113.9"
    assert client_key(_request({})) == "10.0.0.1"
    assert client_key(_request({}, host=None)) == "unknown"


def test_two_clients_behind_one_proxy_do_not_share_a_bucket() -> None:
    limiter = RateLimiter({"login": (2, 60.0)})
    a = _request({"x-forwarded-for": "203.0.113.9"})
    b = _request({"x-forwarded-for": "198.51.100.4"})
    limiter.check("login", client_key(a))
    limiter.check("login", client_key(a))
    with pytest.raises(QuotaExceeded):  # the first client is out of tokens
        limiter.check("login", client_key(a))
    limiter.check("login", client_key(b))  # the second client still has its own
