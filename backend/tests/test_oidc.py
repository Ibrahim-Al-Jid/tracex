"""OIDC flow against an in-process fake provider (httpx MockTransport). Not a real provider."""
from __future__ import annotations

import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from tracex.core.errors import Unauthenticated
from tracex.modules.identity.oidc import OidcClient, OidcConfig

ISS = "https://idp.test"
CFG = OidcConfig(ISS, "client-1", "s3cret", "https://localhost/auth/callback")
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwks() -> dict:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    jwk.update(kid="k1", alg="RS256", use="sig")
    return {"keys": [jwk]}


def make_client(claims_override=None, signing_key=KEY):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"issuer": ISS, "authorization_endpoint": ISS + "/auth",
                                             "token_endpoint": ISS + "/token", "jwks_uri": ISS + "/jwks"})
        if req.url.path == "/jwks":
            return httpx.Response(200, json=_jwks())
        if req.url.path == "/token":
            form = parse_qs(req.content.decode())
            seen["verifier"] = form["code_verifier"][0]
            claims = {"iss": ISS, "aud": "client-1", "sub": "user-1", "iat": int(time.time()), "exp": int(time.time()) + 300,
                      "nonce": seen["nonce"], **(claims_override or {})}
            return httpx.Response(200, json={"id_token": jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "k1"})})
        return httpx.Response(404)

    c = OidcClient(CFG, b"k" * 32, httpx.Client(transport=httpx.MockTransport(handler)))
    return c, seen


def _begin(c, seen):
    url, sealed = c.begin()
    q = parse_qs(urlparse(url).query)
    seen["nonce"] = q["nonce"][0]
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == [CFG.redirect_uri]
    return q["state"][0], sealed


def test_happy_path():
    c, seen = make_client()
    state, sealed = _begin(c, seen)
    ident = c.complete("code", state, sealed)
    assert (ident.issuer, ident.subject) == (ISS, "user-1")
    assert len(seen["verifier"]) >= 43


@pytest.mark.parametrize("override,key", [
    ({"aud": "someone-else"}, KEY), ({"iss": "https://evil.test"}, KEY), ({"exp": int(time.time()) - 10}, KEY),
    ({"nonce": "wrong"}, KEY), ({}, OTHER),
])
def test_bad_tokens_rejected(override, key):
    c, seen = make_client(override, key)
    state, sealed = _begin(c, seen)
    with pytest.raises(Unauthenticated):
        c.complete("code", state, sealed)


def test_state_mismatch_and_missing_cookie():
    c, seen = make_client()
    state, sealed = _begin(c, seen)
    with pytest.raises(Unauthenticated):
        c.complete("code", "other-state", sealed)
    with pytest.raises(Unauthenticated):
        c.complete("code", state, None)
    with pytest.raises(Unauthenticated):
        c.complete("code", state, "garbage")


def test_alg_none_rejected():
    c, seen = make_client()
    state, sealed = _begin(c, seen)
    tok = jwt.encode({"iss": ISS, "aud": "client-1", "sub": "x", "iat": 1, "exp": 9999999999, "nonce": seen["nonce"]},
                     None, algorithm="none", headers={"kid": "k1"})
    with pytest.raises(Unauthenticated):
        c.verify_id_token(tok, seen["nonce"], _jwks())
