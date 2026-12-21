"""D2: Provider Credential Verification & Failure Handling tests.

Covers all four adapters (OpenAI, Anthropic, Gemini, OpenRouter) plus the fake dev adapter.
Mocked tests run without real API credentials. Real-provider tests are in
tests/test_model_gateway_live.py and require explicitly supplied local environment variables
(never committed).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, Mock

import anthropic
import httpx
import httpx2
import openai
import pytest
from google import genai
from google.genai import errors as google_errors
from google.genai import types as google_types
from tests.test_api_flow import env  # noqa: F401  (shared PostgreSQL-backed API fixture)

from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.providers import (
    AnthropicProvider,
    GeminiProvider,
    MalformedResponse,
    ModelNotAvailable,
    OpenAIProvider,
    OpenRouterProvider,
)
from tracex.agents.models.selector import ModelSelector
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection

CANARY = "synthetic-private-value-654321"


def _secrets() -> Mock:
    s = Mock()
    s.get.return_value = CANARY
    return s


def _gateway(adapters=None, secrets=None, verification_timeout: float = 10):
    secrets = secrets or _secrets()
    adapters = adapters or []
    return ModelGateway(ModelSelector.load(), secrets, load_limits(), adapters,
                        verification_timeout=verification_timeout)


def _http_error(status, body=None):
    response = httpx2.Response(status, request=httpx2.Request("GET", "https://api.example.com/v1/test"),
                               json=body or {})
    return openai.APIStatusError("auth error", response=response, body=body or {})


def _client(provider, model, reply):
    """A real SDK client per provider whose transport answers from ``reply``."""
    if provider == "openai":
        return openai.AsyncOpenAI(api_key=CANARY, max_retries=0, base_url="https://api.openai.com/v1",
                                  http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)))
    if provider == "anthropic":
        return anthropic.AsyncAnthropic(api_key=CANARY, max_retries=0, base_url="https://api.anthropic.com",
                                        open_telemetry=False,
                                        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)))
    if provider == "gemini":
        return genai.Client(api_key=CANARY, vertexai=False, http_options=google_types.HttpOptions(
            httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
            base_url="https://generativelanguage.googleapis.com"))
    return httpx.AsyncClient(base_url="https://openrouter.ai/api/v1/", headers={"Authorization": f"Bearer {CANARY}"},
                             transport=httpx.MockTransport(reply))


def _denial(provider, status):
    """The error body each provider sends when it refuses a request."""
    if provider == "openai":
        return httpx2.Response(status, json={"error": {"message": "denied", "type": "invalid_request_error",
                                                       "code": "model_not_found"}})
    if provider == "anthropic":
        kind = "permission_error" if status == 403 else "not_found_error"
        return httpx2.Response(status, json={"type": "error", "error": {"type": kind, "message": "denied"}})
    if provider == "gemini":
        return httpx.Response(status, json={"error": {
            "code": status, "message": "denied", "status": "PERMISSION_DENIED" if status == 403 else "NOT_FOUND",
        }})
    return httpx.Response(status, json={"error": {"message": "denied"}})


# ---------------------------------------------------------------------------
# 1. Valid credential → ready (all four adapters)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("adapter_cls", "provider"), [
    (OpenAIProvider, "openai"),
    (AnthropicProvider, "anthropic"),
    (GeminiProvider, "gemini"),
    (OpenRouterProvider, "openrouter"),
])
def test_valid_credential_ready(monkeypatch, adapter_cls, provider):
    """A valid key verifies to ready for every adapter."""
    adapter = adapter_cls()
    model = next(iter(ModelSelector.load().profiles[provider].models))

    def reply(outgoing):
        if provider == "gemini":
            return httpx.Response(200, json={"name": f"models/{model}", "supported_actions": ["generateContent"]})
        if provider == "openrouter":
            # OpenRouter uses plain httpx (the SDKs use httpx2).
            return httpx.Response(200, json={"data": {"is_management_key": False, "is_provisioning_key": False}})
        return httpx2.Response(200, json={"id": model, "object": "model", "type": "model"})

    if provider == "openai":
        client = openai.AsyncOpenAI(api_key=CANARY, max_retries=0, base_url="https://api.openai.com/v1",
                                    http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)))
    elif provider == "anthropic":
        client = anthropic.AsyncAnthropic(api_key=CANARY, max_retries=0, base_url="https://api.anthropic.com",
                                          open_telemetry=False,
                                          http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)))
    elif provider == "gemini":
        client = genai.Client(api_key=CANARY, vertexai=False,
                              http_options=google_types.HttpOptions(
                                  httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)),
                                  base_url="https://generativelanguage.googleapis.com"))
    else:
        client = httpx.AsyncClient(base_url="https://openrouter.ai/api/v1/",
                                   headers={"Authorization": f"Bearer {CANARY}"},
                                   transport=httpx.MockTransport(reply))

    monkeypatch.setattr(adapter, "client", lambda *_: client)
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection(provider, "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "ready"
    assert result.error_code is None
    assert result.verified_at is not None
    assert result.duration_ms >= 0
    assert CANARY not in result.model_dump_json()


# ---------------------------------------------------------------------------
# 2. Invalid credential → invalid (authentication_failed)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("adapter_cls", "provider"), [
    (OpenAIProvider, "openai"),
    (AnthropicProvider, "anthropic"),
    (GeminiProvider, "gemini"),
    (OpenRouterProvider, "openrouter"),
])
def test_invalid_credential_rejected(monkeypatch, adapter_cls, provider):
    """An invalid key is rejected: status invalid, not activated, no key in response."""
    adapter = adapter_cls()
    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=_http_error(401)))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection(provider, "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "invalid"
    assert result.error_code == "authentication_failed"
    assert CANARY not in result.model_dump_json()


# ---------------------------------------------------------------------------
# 2b. Valid key without access to the catalogue model -> model_not_available
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("adapter_cls", "provider"), [
    (OpenAIProvider, "openai"),
    (AnthropicProvider, "anthropic"),
    (GeminiProvider, "gemini"),
])
@pytest.mark.parametrize("status", [403, 404])
def test_a_model_lookup_denial_is_model_not_available(monkeypatch, adapter_cls, provider, status):
    """These run the adapter's own verification, which is a model lookup, so a 403 or 404 there is the model."""
    adapter = adapter_cls()
    model = next(iter(ModelSelector.load().profiles[provider].models))
    monkeypatch.setattr(adapter, "client", lambda *_: _client(provider, model, lambda _: _denial(provider, status)))
    gw = _gateway([adapter], secrets=_secrets())
    result = asyncio.run(gw.verify(ModelConnection(provider, "secret://test", "pending_verification")))
    assert result.status == "model_not_available"
    assert result.error_code == "model_not_available"
    assert "cannot use the configured model" in result.message
    assert CANARY not in result.model_dump_json()


@pytest.mark.parametrize(("status", "expected_status", "expected_code"), [
    (403, "invalid", "authentication_failed"),
    (404, "error", "verification_failed"),
])
def test_openrouter_key_check_denial_is_not_a_model_problem(monkeypatch, status, expected_status, expected_code):
    """OpenRouter verifies with GET /key, so a 403 or 404 there is a key or endpoint problem, never the model."""
    adapter = OpenRouterProvider()
    monkeypatch.setattr(adapter, "client", lambda *_: _client("openrouter", None, lambda _: _denial("openrouter", status)))
    gw = _gateway([adapter], secrets=_secrets())
    result = asyncio.run(gw.verify(ModelConnection("openrouter", "secret://test", "pending_verification")))
    assert (result.status, result.error_code) == (expected_status, expected_code)
    assert CANARY not in result.model_dump_json()


def test_model_not_available_is_stored_and_never_enables_the_connection(env, monkeypatch):  # noqa: F811
    """The status survives the round trip to the database and keeps the connection unusable."""
    _, _, login = env
    cl, h = login("a")
    monkeypatch.setattr(OpenAIProvider, "verify", AsyncMock(side_effect=ModelNotAvailable()))
    created = cl.post("/v1/model-connections", json={"provider": "openai", "api_key": CANARY}, headers=h)
    path = f"/v1/model-connections/{created.json()['id']}"
    verified = cl.post(f"{path}/verify", headers=h)
    assert verified.status_code == 200
    assert verified.json()["status"] == "model_not_available"
    assert verified.json()["error_code"] == "model_not_available"
    listed = cl.get("/v1/model-connections")
    assert [item["status"] for item in listed.json()["items"]] == ["model_not_available"]
    history = cl.get(f"{path}/history")
    assert [(item["status"], item["error_code"]) for item in history.json()["items"]] == [
        ("model_not_available", "model_not_available"),
    ]


# ---------------------------------------------------------------------------
# 3. Credential expiration when distinguishable (Gemini API_KEY_EXPIRED)
# ---------------------------------------------------------------------------

def test_gemini_expired_credential_distinguished(monkeypatch):
    """Gemini reports key expiration separately from generic authentication failure."""
    adapter = GeminiProvider()

    class FakeError(google_errors.APIError):
        def __init__(self):
            self.code = 400
            self.details = {
                "error": {
                    "message": "API key expired",
                    "details": [{"reason": "API_KEY_EXPIRED"}],
                }
            }

    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=FakeError()))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("gemini", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "invalid"
    assert result.error_code == "credential_expired"
    assert CANARY not in result.model_dump_json()


def test_gemini_invalid_credential_not_confused_with_revoked(monkeypatch):
    """Gemini's API_KEY_INVALID still maps to invalid (not revoked)."""
    adapter = GeminiProvider()

    class FakeError(google_errors.APIError):
        def __init__(self):
            self.code = 400
            self.details = {
                "error": {
                    "message": "API key invalid",
                    "details": [{"reason": "API_KEY_INVALID"}],
                }
            }

    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=FakeError()))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("gemini", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "invalid"
    assert result.error_code == "authentication_failed"


# ---------------------------------------------------------------------------
# 4. Malformed provider response → malformed_response
# ---------------------------------------------------------------------------

def test_malformed_response_rejected(monkeypatch):
    """A response that does not match the expected format is malformed_response."""
    adapter = OpenAIProvider()
    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=ValueError("garbage")))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "malformed_response"
    assert result.error_code == "malformed_response"


# ---------------------------------------------------------------------------
# 5. Rate limit → rate_limited (with Retry-After respected)
# ---------------------------------------------------------------------------

def test_rate_limit_not_marked_invalid(monkeypatch):
    """A 429 rate limit yields rate_limited, never invalid."""
    adapter = OpenAIProvider()
    response = httpx2.Response(429, request=httpx2.Request("GET", "https://api.openai.com/v1/models/test"))
    response.headers["retry-after"] = "2"
    exc = openai.APIStatusError("rate limited", response=response, body=None)
    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=exc))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    gw.verification_timeout = 0.5
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "rate_limited"
    assert result.error_code == "rate_limited"


# ---------------------------------------------------------------------------
# 6. Provider unavailable → unavailable (credential preserved)
# ---------------------------------------------------------------------------

def test_provider_unavailable_preserved(monkeypatch):
    """A 503 provider outage yields unavailable; the connection keeps its credential."""
    adapter = OpenAIProvider()
    response = httpx2.Response(503, request=httpx2.Request("GET", "https://api.openai.com/v1/models/test"))
    exc = openai.APIStatusError("unavailable", response=response, body=None)
    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=exc))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "unavailable"
    assert result.error_code == "provider_unavailable"


# ---------------------------------------------------------------------------
# 7. Timeout → timeout
# ---------------------------------------------------------------------------

def test_verification_timeout(monkeypatch):
    """A stalled verification returns timeout, cancels the operation."""
    adapter = OpenAIProvider()

    async def stalled(*args):
        await asyncio.sleep(30)

    monkeypatch.setattr(adapter, "verify", stalled)
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    gw.verification_timeout = 0.05
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "timeout"
    assert result.error_code == "verification_timeout"


# ---------------------------------------------------------------------------
# 8. Retry behavior (bounded, no infinite loops)
# ---------------------------------------------------------------------------

def test_retry_bounded_eventually_succeeds(monkeypatch):
    """A rate-limited first attempt followed by success ends ready after retries."""
    call_count = 0

    async def flaky(key, model, timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            response = httpx2.Response(429, request=httpx2.Request("GET", "https://api.openai.com/v1/models/test"))
            response.headers["retry-after"] = "0.1"
            raise openai.APIStatusError("rate limited", response=response, body=None)

    adapter = OpenAIProvider()
    monkeypatch.setattr(adapter, "verify", flaky)
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "ready"
    assert call_count == 2


def test_retry_bounded_never_infinite(monkeypatch):
    """Persistent rate limits do not loop forever; they yield rate_limited."""
    adapter = OpenAIProvider()
    response = httpx2.Response(429, request=httpx2.Request("GET", "https://api.openai.com/v1/models/test"))
    response.headers["retry-after"] = "120"
    exc = openai.APIStatusError("rate limited", response=response, body=None)
    monkeypatch.setattr(adapter, "verify", AsyncMock(side_effect=exc))
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection("openai", "secret://test", "pending_verification")
    result = asyncio.run(gw.verify(conn))
    assert result.status == "rate_limited"


# ---------------------------------------------------------------------------
# 9-17. Integration tests (require real PostgreSQL via env fixture)
# ---------------------------------------------------------------------------

def test_successful_verification_updates_status_to_ready(env, monkeypatch):  # noqa: F811
    """End-to-end: verify sets the DB status to ready."""
    eng, _, login = env
    cl, h = login("a")
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(return_value=None))
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    assert created.status_code == 201
    cid = created.json()["id"]
    verified = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert verified.status_code == 200
    assert verified.json()["status"] == "ready"
    assert verified.json()["error_code"] is None
    assert verified.json()["verified_at"] is not None


def test_failed_verification_never_ready(env, monkeypatch):  # noqa: F811
    """A failed verification leaves the connection in a failure state, never ready."""
    eng, _, login = env
    cl, h = login("a")
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(side_effect=_http_error(401)))
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    cid = created.json()["id"]
    verified = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert verified.status_code == 200
    assert verified.json()["status"] != "ready"
    assert verified.json()["status"] == "invalid"


def test_a_missing_secret_and_a_silent_store_are_stored_and_served_differently(env, monkeypatch):  # noqa: F811
    """Through the API and the row: a gone secret says to replace the key, a store that did not answer says retry."""
    from tracex.infrastructure.secrets.store import LocalSecretStore, SecretStoreMissing, SecretStoreUnavailable

    eng, _, login = env
    cl, h = login("a")
    cid = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h).json()["id"]
    real_get = LocalSecretStore.get

    def gone(self, ref):
        raise SecretStoreMissing("secret not available")

    monkeypatch.setattr(LocalSecretStore, "get", gone)
    missing = cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()
    assert (missing["status"], missing["error_code"]) == ("unavailable", "credential_unavailable")
    assert "Replace the key" in missing["message"]

    def silent(self, ref):
        raise SecretStoreUnavailable

    monkeypatch.setattr(LocalSecretStore, "get", silent)
    outage = cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()
    assert (outage["status"], outage["error_code"]) == ("unavailable", None)
    assert "Try again later" in outage["message"]
    listed = cl.get("/v1/model-connections", headers=h).json()["items"][0]
    assert listed["error_code"] is None and "Try again later" in listed["message"]
    history = cl.get(f"/v1/model-connections/{cid}/history", headers=h).json()["items"]
    assert [i["error_code"] for i in history] == [None, "credential_unavailable"]
    assert CANARY not in repr((missing, outage, listed, history))
    monkeypatch.setattr(LocalSecretStore, "get", real_get)


def test_a_store_that_refuses_the_deployment_is_not_offered_as_a_retry(env, monkeypatch):  # noqa: F811
    """A refused permission is a deployment fault: its own code and 500, never the retry-later answer."""
    from tracex.infrastructure.secrets.store import LocalSecretStore, SecretStoreDenied

    eng, _, login = env
    cl, h = login("a")

    def refused(self, value):
        raise SecretStoreDenied

    monkeypatch.setattr(LocalSecretStore, "put", refused)
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    assert created.status_code == 500
    assert created.json()["code"] == "secret_store_denied"
    assert created.json()["retryable"] is False
    assert "permission" in created.json()["message"] and "later" not in created.json()["message"]
    assert CANARY not in created.text
    assert cl.get("/v1/model-connections", headers=h).json()["items"] == []


def test_new_credentials_start_pending(env):  # noqa: F811
    """A newly created connection has status pending_verification."""
    eng, _, login = env
    cl, h = login("a")
    created = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": CANARY}, headers=h)
    assert created.status_code == 201
    assert created.json()["status"] == "pending_verification"
    assert created.json()["verified_at"] is None


def test_rotation_requires_reverification(env, monkeypatch):  # noqa: F811
    """After rotation, status returns to pending_verification and must be re-verified."""
    eng, _, login = env
    cl, h = login("a")
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(side_effect=[None, None]))
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    cid = created.json()["id"]
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()["status"] == "ready"
    rotated = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": "rotated-synthetic-value"}, headers=h)
    assert rotated.status_code == 200
    assert rotated.json()["status"] == "pending_verification"
    assert rotated.json()["verified_at"] is None
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).json()["status"] == "ready"


def test_old_result_cannot_overwrite_newer_credential(env, monkeypatch):  # noqa: F811
    """Rotating during an in-flight verification prevents the stale result from applying."""
    eng, _, login = env
    cl, h = login("a")
    started = threading.Event()
    release = threading.Event()

    async def slow_verify(self, key, model, timeout):
        if key == CANARY:
            started.set()
            release.wait(timeout=8)

    monkeypatch.setattr(OpenRouterProvider, "verify", slow_verify)
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    cid = created.json()["id"]

    pool = ThreadPoolExecutor(max_workers=1)  # held so the test can shut it down: an abandoned pool keeps its thread
    try:
        pending = pool.submit(cl.post, f"/v1/model-connections/{cid}/verify", headers=h)
        assert started.wait(5)
        rotated = cl.post(f"/v1/model-connections/{cid}/rotate", json={"api_key": "replacement-synthetic"}, headers=h)
        assert rotated.status_code == 200
        assert rotated.json()["status"] == "pending_verification"
        current = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
        assert current.status_code == 200
        assert current.json()["status"] == "ready"
        release.set()
        assert pending.result(timeout=5).status_code == 409
    finally:
        release.set()
        pool.shutdown(wait=True)


def test_concurrent_verification_rejected_with_conflict(env, monkeypatch):  # noqa: F811
    """Two simultaneous verifications: one proceeds, the other gets 409."""
    eng, _, login = env
    cl, h = login("a")
    started = threading.Event()
    release = threading.Event()

    async def hold(self, key, model, timeout):
        started.set()
        release.wait(timeout=8)

    monkeypatch.setattr(OpenRouterProvider, "verify", hold)
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    cid = created.json()["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(cl.post, f"/v1/model-connections/{cid}/verify", headers=h)
        # The first verification has claimed the row and is parked inside the adapter.
        assert started.wait(10)
        f2 = pool.submit(cl.post, f"/v1/model-connections/{cid}/verify", headers=h)
        second = f2.result(timeout=30)
        release.set()
        first = f1.result(timeout=30)
        assert [first.status_code, second.status_code] == [200, 409], (first.status_code, second.status_code)


def test_history_preserves_only_safe_results_and_requires_ownership(env, monkeypatch):  # noqa: F811
    _, _, login = env
    owner, headers = login("a")
    outsider, _ = login("b")
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(side_effect=[_http_error(401), None]))
    created = owner.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=headers)
    path = f"/v1/model-connections/{created.json()['id']}"
    assert owner.post(f"{path}/verify", headers=headers).json()["status"] == "invalid"
    assert owner.post(f"{path}/verify", headers=headers).json()["status"] == "ready"
    response = owner.get(f"{path}/history")
    assert response.status_code == 200
    assert [(item["status"], item["error_code"]) for item in response.json()["items"]] == [
        ("ready", None), ("invalid", "authentication_failed"),
    ]
    assert CANARY not in response.text and "secret://" not in response.text
    assert outsider.get(f"{path}/history").status_code == 404


def test_secret_never_in_logs(env, caplog, monkeypatch):  # noqa: F811
    """The API key is never written to logs."""
    eng, _, login = env
    cl, h = login("a")
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(return_value=None))
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    assert created.status_code == 201
    cl.post(f"/v1/model-connections/{created.json()['id']}/verify", headers=h)
    assert CANARY not in caplog.text


def test_secret_never_in_responses(env, monkeypatch):  # noqa: F811
    """No response body or header contains the secret or the opaque secret_ref."""
    eng, _, login = env
    cl, h = login("a")
    monkeypatch.setattr(OpenRouterProvider, "verify", AsyncMock(return_value=None))
    created = cl.post("/v1/model-connections", json={"provider": "openrouter", "api_key": CANARY}, headers=h)
    assert created.status_code == 201
    cid = created.json()["id"]
    verified = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    listed = cl.get("/v1/model-connections")
    for body in (created.text, verified.text, listed.text):
        assert CANARY not in body
        assert "secret://" not in body


@pytest.mark.parametrize(("adapter_cls", "provider"), [
    (OpenAIProvider, "openai"),
    (AnthropicProvider, "anthropic"),
    (GeminiProvider, "gemini"),
    (OpenRouterProvider, "openrouter"),
])
def test_all_adapters_independent_verification(monkeypatch, adapter_cls, provider):
    """Each adapter verifies independently with its own endpoint and key."""
    adapter = adapter_cls()
    calls = []

    async def tracking_verify(key, model, timeout):
        calls.append((key, model))
        if provider == "openrouter":
            return None
        raise MalformedResponse

    monkeypatch.setattr(adapter, "verify", tracking_verify)
    secrets = _secrets()
    gw = _gateway([adapter], secrets=secrets)
    conn = ModelConnection(provider, "secret://test", "pending_verification")
    asyncio.run(gw.verify(conn))
    assert len(calls) == 1
    assert calls[0][0] == CANARY


# Real-provider verification and generation tests live in tests/test_model_gateway_live.py, which
# skips every case unless TRACEX_TEST_<PROVIDER>_API_KEY is set in the local environment.
