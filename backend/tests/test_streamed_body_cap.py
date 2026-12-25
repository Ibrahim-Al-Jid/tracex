"""The envelope counts a streamed route's body against that route's own configured cap.

The envelope used to exempt every route in ``STREAMED_BODY_ROUTES``: the route bounded its own stream, so the envelope
did not measure it at all. That left one bound in the system where the configuration names two, and it made a route's
cap reachable only by the route itself - a streamed route that read its body without a bound was bounded by nothing.

These tests drive the envelope itself, over routes with the streamed routes' paths, so the counting is asserted without
a database. The same behaviour against the real route, with a project and an asset, is
``test_contract_route.py::test_the_envelope_refuses_a_streamed_body_over_its_own_cap``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from tracex.api import middleware
from tracex.core.limits import load_limits

LIMITS = load_limits()
CONTRACT_PATH = "/v1/projects/{project_id}/assets/{asset_id}/contracts"
UPLOAD_PATH = "/v1/projects/{project_id}/upload-intents/{intent_id}/content"
OBSERVATIONS_PATH = "/v1/projects/{project_id}/assets/{asset_id}/observations"
PLAIN_PATH = "/v1/projects/{project_id}/scans"


def _app() -> FastAPI:
    """The real envelope, over routes that read their body and write nothing.

    ``install`` takes an engine for the audit rows a denial writes; nothing here is denied, so a stand-in is enough and
    no database is needed to answer the question these tests ask.
    """
    app = FastAPI()

    @app.post(CONTRACT_PATH)
    async def contract(project_id: str, asset_id: str, request: Request) -> dict[str, Any]:  # noqa: ARG001
        return {"bytes": len(await request.body())}

    @app.post(OBSERVATIONS_PATH)
    async def observations(project_id: str, asset_id: str, request: Request) -> dict[str, Any]:  # noqa: ARG001
        return {"bytes": len(await request.body())}

    @app.put(UPLOAD_PATH)
    async def upload(project_id: str, intent_id: str, request: Request) -> dict[str, Any]:  # noqa: ARG001
        return {"bytes": len(await request.body())}

    @app.post(PLAIN_PATH)
    async def plain(project_id: str, request: Request) -> dict[str, Any]:  # noqa: ARG001
        return {"bytes": len(await request.body())}

    middleware.install(app, engine=object(), limits=LIMITS)  # type: ignore[arg-type]
    return app


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(_app()) as made:
        yield made


def _chunks(total: int, size: int = 64 * 1024) -> Iterator[bytes]:
    sent = 0
    while sent < total:
        yield b" " * min(size, total - sent)
        sent += size


def test_a_streamed_route_is_counted_against_its_own_cap(client: TestClient) -> None:
    """5 MiB is the contract route's cap: one byte past it is refused by the count, and the refusal names the limit."""
    cap = LIMITS.openapi_or_policy_bytes

    refused = client.post("/v1/projects/p/assets/a/contracts", content=b" " * (cap + 1))

    assert refused.status_code == 413, refused.text
    body = refused.json()
    assert body["code"] == "limit_exceeded"
    assert body["message"] == f"Request body is larger than {cap} bytes (openapi_or_policy_bytes)."
    assert body["retryable"] is False


def test_a_streamed_body_under_its_cap_is_not_refused_by_the_json_bound(client: TestClient) -> None:
    """2 MiB is over `max_json_body_bytes` and under the route's cap, so the route's cap is the one that applies."""
    sent = 2 * 1024 * 1024

    accepted = client.post("/v1/projects/p/assets/a/contracts", content=b" " * sent)

    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["bytes"] == sent


def test_a_chunked_streamed_body_past_the_cap_is_refused_by_the_count(client: TestClient) -> None:
    """No `Content-Length` to read: the count is the only thing that can refuse this, and it does."""
    cap = LIMITS.openapi_or_policy_bytes

    refused = client.post("/v1/projects/p/assets/a/contracts", content=_chunks(cap + 64 * 1024))

    assert refused.status_code == 413, refused.text
    assert "openapi_or_policy_bytes" in refused.json()["message"], refused.text


def test_the_observations_route_is_counted_against_its_own_raw_cap(client: TestClient) -> None:
    """12 MiB is the observation import's raw entry cap: a JSON body carries its content inside an envelope.

    This is the case that keeps the raw cap separate from the 10 MiB content ceiling: a body over the raw cap is refused
    here, before anything parses, and a body under it is not.
    """
    cap = LIMITS.observations_max_request_bytes

    refused = client.post("/v1/projects/p/assets/a/observations", content=b" " * (cap + 1))
    accepted = client.post("/v1/projects/p/assets/a/observations", content=b" " * (cap - 1024))

    assert refused.status_code == 413, refused.text
    assert refused.json()["message"] == f"Request body is larger than {cap} bytes (observations_max_request_bytes)."
    assert accepted.status_code == 200, accepted.text


def test_an_ordinary_route_keeps_the_json_bound(client: TestClient) -> None:
    """The route-scoped cap is not a licence on other routes: they stay bounded by `max_json_body_bytes`."""
    bound = LIMITS.max_json_body_bytes

    refused = client.post("/v1/projects/p/scans", content=b" " * (bound + 1))

    assert refused.status_code == 413, refused.text
    assert refused.json()["message"] == "Request body is too large."


def test_the_upload_path_is_not_counted_by_this_envelope(client: TestClient) -> None:
    """An upload is bounded by the size its intent declared, which the envelope cannot know: 2 MiB passes here."""
    sent = 2 * 1024 * 1024

    accepted = client.put("/v1/projects/p/upload-intents/i/content", content=b" " * sent)

    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["bytes"] == sent


def test_body_cap_names_the_bound_that_applies_to_each_shape_of_request() -> None:
    """The routing rule itself: a streamed route's own cap, the JSON bound, and the one path this envelope leaves alone."""
    streamed = middleware.body_cap("POST", "/v1/projects/p/assets/a/contracts", LIMITS)
    plain = middleware.body_cap("POST", "/v1/projects/p/scans", LIMITS)

    assert streamed == (LIMITS.openapi_or_policy_bytes, "openapi_or_policy_bytes")
    assert plain == (LIMITS.max_json_body_bytes, None)
    assert middleware.body_cap("POST", "/v1/projects/p/assets/a/observations", LIMITS) == (
        LIMITS.observations_max_request_bytes, "observations_max_request_bytes")
    assert middleware.body_cap("PUT", "/v1/projects/p/upload-intents/i/content", LIMITS) is None
    # The method is part of the key: the same path under another method is not the streamed route.
    assert middleware.body_cap("GET", "/v1/projects/p/assets/a/contracts", LIMITS) == (
        LIMITS.max_json_body_bytes, None)
