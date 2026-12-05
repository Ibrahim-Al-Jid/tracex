"""Buckets are keyed on the caller, not on the nginx proxy in front of it, and not on anything the caller chooses."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tracex.core.errors import QuotaExceeded
from tracex.core.settings import Settings
from tracex.security.rate_limit import RateLimiter, client_key

PROXY = "172.30.0.5"


def _request(headers: dict[str, str], host: str | None = PROXY):
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host) if host else None)


def test_client_key_prefers_the_forwarded_client_behind_a_trusted_proxy() -> None:
    assert client_key(_request({"x-forwarded-for": "203.0.113.9, 172.30.0.5"}), ["172.30.0.0/24"]) == "203.0.113.9"
    assert client_key(_request({}), ["172.30.0.0/24"]) == PROXY
    assert client_key(_request({}, host=None), ["172.30.0.0/24"]) == "unknown"


def test_a_forwarded_header_from_an_untrusted_peer_is_ignored() -> None:
    """The header is whatever the caller sends unless a proxy we put in front wrote it."""
    caller = _request({"x-forwarded-for": "203.0.113.9"}, host="198.51.100.7")
    assert client_key(caller) == "198.51.100.7"  # no proxy configured: the socket peer is the caller
    assert client_key(caller, ["172.30.0.0/24"]) == "198.51.100.7"  # a peer outside the trusted network too
    # Spoofing the header therefore buys a caller nothing: it cannot pick its own bucket.
    assert client_key(caller, ["172.30.0.0/24"]) == client_key(_request({}, host="198.51.100.7"), ["172.30.0.0/24"])


def test_a_chain_of_our_own_proxies_names_the_caller() -> None:
    chain = _request({"x-forwarded-for": "203.0.113.9, 172.30.0.6"}, host=PROXY)
    assert client_key(chain, ["172.30.0.0/24"]) == "203.0.113.9"  # the second proxy hop is skipped
    # A chain we cannot read is not a chain we believe.
    assert client_key(_request({"x-forwarded-for": "not-an-address"}, host=PROXY), ["172.30.0.0/24"]) == PROXY


def test_two_clients_behind_one_proxy_do_not_share_a_bucket() -> None:
    limiter = RateLimiter({"login": (2, 60.0)})
    a = _request({"x-forwarded-for": "203.0.113.9"})
    b = _request({"x-forwarded-for": "198.51.100.4"})
    limiter.check("login", client_key(a, ["172.30.0.0/24"]))
    limiter.check("login", client_key(a, ["172.30.0.0/24"]))
    with pytest.raises(QuotaExceeded):  # the first client is out of tokens
        limiter.check("login", client_key(a, ["172.30.0.0/24"]))
    limiter.check("login", client_key(b, ["172.30.0.0/24"]))  # the second client still has its own


def test_one_untrusted_caller_cannot_spend_another_callers_bucket() -> None:
    limiter = RateLimiter({"login": (1, 60.0)})
    victim = client_key(_request({"x-forwarded-for": "203.0.113.9"}), ["172.30.0.0/24"])
    attacker = client_key(_request({"x-forwarded-for": "203.0.113.9"}, host="198.51.100.7"), ["172.30.0.0/24"])
    assert attacker != victim  # naming the victim in the header does not reach the victim's bucket
    limiter.check("login", victim)
    limiter.check("login", attacker)
    with pytest.raises(QuotaExceeded):
        limiter.check("login", victim)


def test_a_trusted_proxy_list_is_validated_at_startup() -> None:
    assert Settings(trusted_proxies=["172.30.0.0/24", "10.1.2.3"]).trusted_proxies == ["172.30.0.0/24", "10.1.2.3"]
    assert Settings().trusted_proxies == []  # nothing is trusted unless the deployment says so
    with pytest.raises(ValidationError):
        Settings(trusted_proxies=["edge-proxy"])  # a name is not an address, and would never match a peer


def test_one_ipv6_subscriber_is_one_bucket_whatever_address_it_uses() -> None:
    """A /64 is handed to one customer and every address in it is theirs, so keying on the full address gave them a
    fresh bucket per address and the limit counted nothing."""
    first = client_key(_request({}, host="2001:db8:1234:5678::1"))
    second = client_key(_request({}, host="2001:db8:1234:5678:aaaa:bbbb:cccc:dddd"))
    assert first == second == "2001:db8:1234:5678::/64"
    assert client_key(_request({}, host="2001:db8:1234:5679::1")) != first  # a different /64 is a different caller


def test_a_forwarded_ipv6_caller_is_keyed_on_its_network_too() -> None:
    got = client_key(_request({"x-forwarded-for": "2001:db8:9::5, 172.30.0.5"}), ["172.30.0.0/24"])
    assert got == "2001:db8:9::/64"


def test_an_ipv4_caller_and_its_mapped_form_are_the_same_bucket() -> None:
    assert client_key(_request({}, host="198.51.100.7")) == "198.51.100.7"
    assert client_key(_request({}, host="::ffff:198.51.100.7")) == "198.51.100.7"
