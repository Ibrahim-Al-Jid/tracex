"""OIDC authorization-code flow with PKCE, state and nonce (ADR-008, Blueprint 06).

The backend owns the flow; the browser never sees provider tokens. ID tokens are verified for
signature (JWKS), issuer, audience, expiry and nonce. The callback destination is fixed server-side.
Verified against an in-process fake provider (tests); NOT yet against a real provider (P1 open item).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken

from tracex.core.errors import Unauthenticated, Unavailable


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uri: str


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    display_name: str | None


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class OidcClient:
    def __init__(self, cfg: OidcConfig, state_key: bytes, http: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"tracex-oidc-state" + state_key).digest()))
        self._http = http or httpx.Client(timeout=10.0)
        self._discovery: dict[str, Any] | None = None

    def _meta(self) -> dict[str, Any]:
        if self._discovery is None:
            try:
                r = self._http.get(self.cfg.issuer.rstrip("/") + "/.well-known/openid-configuration")
                r.raise_for_status()
                self._discovery = r.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise Unavailable("Identity provider is unavailable.") from exc
            if self._discovery.get("issuer") != self.cfg.issuer:
                self._discovery = None
                raise Unavailable("Identity provider metadata mismatch.")
        return self._discovery

    def begin(self) -> tuple[str, str]:
        """Return (authorization_url, sealed_state_cookie_value)."""
        state, nonce, verifier = (secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48))
        sealed = self._fernet.encrypt(json.dumps({"s": state, "n": nonce, "v": verifier}).encode()).decode()
        params = {
            "response_type": "code", "client_id": self.cfg.client_id, "redirect_uri": self.cfg.redirect_uri,
            "scope": "openid profile", "state": state, "nonce": nonce,
            "code_challenge": _pkce_challenge(verifier), "code_challenge_method": "S256",
        }
        return self._meta()["authorization_endpoint"] + "?" + urlencode(params), sealed

    def complete(self, code: str, state: str, sealed: str | None) -> Identity:
        if not sealed:
            raise Unauthenticated("Login state missing.")
        try:
            data = json.loads(self._fernet.decrypt(sealed.encode(), ttl=600))
        except (InvalidToken, ValueError) as exc:
            raise Unauthenticated("Login state invalid or expired.") from exc
        if not secrets.compare_digest(data["s"], state):
            raise Unauthenticated("Login state mismatch.")
        meta = self._meta()
        try:
            resp = self._http.post(
                meta["token_endpoint"],
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": self.cfg.redirect_uri,
                      "client_id": self.cfg.client_id, "client_secret": self.cfg.client_secret,
                      "code_verifier": data["v"]},
            )
            resp.raise_for_status()
            id_token = resp.json()["id_token"]
            jwks = self._http.get(meta["jwks_uri"])
            jwks.raise_for_status()
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise Unauthenticated("Login could not be completed.") from exc
        return self.verify_id_token(id_token, data["n"], jwks.json())

    def verify_id_token(self, id_token: str, nonce: str, jwks: dict[str, Any]) -> Identity:
        try:
            header = jwt.get_unverified_header(id_token)
            if header.get("alg") not in ("RS256", "ES256"):
                raise Unauthenticated("Unsupported token algorithm.")
            key = next((jwt.PyJWK(k).key for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)
            if key is None:
                raise Unauthenticated("Unknown signing key.")
            claims = jwt.decode(
                id_token, key=key, algorithms=["RS256", "ES256"], audience=self.cfg.client_id, issuer=self.cfg.issuer,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise Unauthenticated("Token rejected.") from exc
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise Unauthenticated("Token nonce mismatch.")
        return Identity(issuer=claims["iss"], subject=str(claims["sub"]), display_name=claims.get("name"))
