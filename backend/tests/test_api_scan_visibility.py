"""The 202 that names a scan is only honest if that scan can be read at once.

The request transaction commits in ``conn_dep``'s teardown, and ``envelope`` (a ``BaseHTTPMiddleware``) forwards the
response before that teardown runs, so a caller that read ``.../scans/{id}/status`` straight after the 202 could get
404 for a scan that already existed. A client that waits for the whole request cannot show that window; this test
reads the tables on a second connection at the moment the response starts, which is the moment the caller is told.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import make_world

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "y" * 40
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _counts(engine: Any, project_id: Any) -> tuple[int, int]:
    with engine.connect() as conn:
        return (conn.execute(text("SELECT count(*) FROM reviews WHERE project_id=:p"), {"p": project_id}).scalar_one(),
                conn.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"), {"p": project_id}).scalar_one())


def test_a_created_scan_is_readable_on_another_connection_before_the_answer_is_sent(engine, tmp_path) -> None:
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        token = sessions.create_session(c, world["account_id"], NOW, 3600)
    # make_world already left one active run behind, and this test creates a second scan on the same account.
    app = create_app(engine, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                      secret_store_dir=tmp_path / "sec"),
                     load_limits().model_copy(update={"active_reviews_per_account": 5}), clock=lambda: NOW)
    before = _counts(engine, world["project_id"])
    at_answer: list[tuple[int, int]] = []

    class Reader:
        """Reads the scan tables on their own connection the instant the answer starts leaving."""

        async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
            async def answer(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start" and scope["path"].endswith("/scans"):
                    at_answer.append(_counts(engine, world["project_id"]))
                await send(message)
            await app(scope, receive, answer)

    async def flow() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=Reader()), base_url=ORIGIN) as client:
            client.cookies.set(COOKIE_NAME, token)
            created = await client.post(f"/v1/projects/{world['project_id']}/scans",
                                        json={"asset_id": str(world["asset_id"])},
                                        headers={"Origin": ORIGIN, "Idempotency-Key": "readable-at-once-1",
                                                 "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))})
            assert created.status_code == 202, created.text
            scan_id = created.json()["scan_id"]
            status = await client.get(f"/v1/projects/{world['project_id']}/scans/{scan_id}/status")
            assert status.status_code == 200, status.text
            assert status.json()["state"] == "queued"
    asyncio.run(flow())
    assert at_answer == [(before[0] + 1, before[1] + 1)], (
        "the review and its first run have to be committed before the 202 starts leaving: a caller that reads the "
        f"status as soon as it has the id otherwise gets 404 (rows at the answer: {at_answer}, before: {before})")
