"""The JSON body bound is measured on the bytes that arrive, not on the header that announces them.

The envelope refused a body only when its Content-Length said it was too large. A chunked body carries no such header,
and a header that understates the body it describes is the caller's claim rather than a measurement, so both reached
the parser unbounded. These tests send what a caller can send: a chunked body past the bound, a body whose header
lies about it, a body inside the bound, and an upload, which has its own bound and must not be refused by this one.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from tests.conftest import alembic_config

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings

ORIGIN = "https://localhost"
SECRET = "x" * 40
BOUND = load_limits().max_json_body_bytes


@pytest.fixture()
def app(fresh_db_url: str, tmp_path: Path) -> Any:
    command.upgrade(alembic_config(fresh_db_url), "head")
    engine = create_engine(fresh_db_url)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    built = create_app(engine, settings, load_limits())
    yield built
    engine.dispose()


def _asgi_post(app: Any, *, path: str, headers: list[tuple[str, str]], body: list[bytes]) -> tuple[int, dict[str, str]]:
    """Drive the application directly, so a header can say one thing while the body says another."""

    async def run() -> tuple[int, dict[str, str]]:
        messages = [{"type": "http.request", "body": chunk, "more_body": i < len(body) - 1}
                    for i, chunk in enumerate(body)]
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
            "root_path": "", "server": ("testserver", 80), "client": ("127.0.0.1", 1234),
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers],
        }
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return messages.pop(0) if messages else {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        await app(scope, receive, send)
        start = next(m for m in sent if m["type"] == "http.response.start")
        headers_out = {k.decode(): v.decode() for k, v in start["headers"]}
        return start["status"], headers_out

    return asyncio.run(run())


def test_a_chunked_body_past_the_bound_is_refused(app) -> None:
    """No Content-Length at all: the header check has nothing to read, and the bound has to count."""
    client = TestClient(app, base_url=ORIGIN)
    chunk = b" " * (BOUND // 2 + 1)
    response = client.post("/auth/login", content=iter([chunk, chunk]), headers={"Content-Type": "application/json"})
    assert response.status_code == 413, response.text
    body = response.json()
    assert body["code"] == "limit_exceeded"
    assert body["message"] == "Request body is too large."
    assert body["retryable"] is False
    assert body["request_id"]
    # An early rejection leaves through the same envelope as any other answer.
    assert response.headers["X-Request-Id"] == body["request_id"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"


def test_a_body_that_understates_its_length_is_refused(app) -> None:
    """The header says 10 bytes and the body sends more: the caller's claim is not the measurement."""
    body = [b"{" + b" " * (BOUND + 1) + b"}"]
    status, headers = _asgi_post(app, path="/auth/login",
                                 headers=[("content-type", "application/json"), ("content-length", "10")],
                                 body=body)
    assert status == 413
    assert headers["content-type"] == "application/json"


def test_a_body_inside_the_bound_still_reaches_the_route(app) -> None:
    client = TestClient(app, base_url=ORIGIN)
    response = client.post("/auth/login", content=b"{bad", headers={"Content-Type": "application/json"})
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "malformed_request"


def test_the_upload_path_keeps_its_own_bound(app) -> None:
    """An upload is streamed under the size its intent declared, so this bound does not apply to it."""
    client = TestClient(app, base_url=ORIGIN)
    response = client.put("/v1/projects/p/upload-intents/i/content", content=b"x" * (BOUND + 1024))
    assert response.status_code != 413, response.text
    assert response.status_code == 401  # unauthenticated: it reached the route, which is the point
