"""A POST that answers 202 means the scan it named can be read at that moment.

The route's transaction used to commit in the request-scoped dependency teardown, which FastAPI runs *after* the
response has gone to the client. A client that read the status as soon as it had the 202 could therefore be told the
scan it had just created does not exist: `scripts/docker_scan_smoke.sh` creates a scan and reads its status in the next
request, and a run that did exactly that got a 404 114ms after the 202.

The check below reads the status at the exact moment the response is handed to the server - a client cannot read it any
earlier - so it fails on the old ordering and passes on the new one without depending on timing.
"""
from __future__ import annotations

import asyncio
import json

from fastapi.routing import APIRoute
from tests.test_api_flow import ORIGIN, env, setup_project, zip_bytes  # noqa: F401

from tracex.security.session_policy import COOKIE_NAME

CONN_DEP_NAME = "conn_dep"


def _scope(method: str, path: str, headers: dict[str, str]) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
        "client": ("127.0.0.1", 4321),
        "server": ("testserver", 80),
    }


async def _call(app, method: str, path: str, headers: dict[str, str], body: bytes = b"") -> tuple[int, bytes]:
    """One request through the real ASGI app; the status and the body it answered."""
    scope = _scope(method, path, headers)
    sent = {"body": False}
    answer: dict = {"status": 0, "body": b""}

    async def receive():
        if not sent["body"]:
            sent["body"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        if message["type"] == "http.response.start":
            answer["status"] = message["status"]
        elif message["type"] == "http.response.body":
            answer["body"] += message.get("body", b"")

    await app(scope, receive, send)
    return answer["status"], answer["body"]


async def _post_then_read_at_response(app, path: str, headers: dict[str, str], body: bytes) -> dict:
    """POST a scan and read its status while the POST's response is still being handed over."""
    scope = _scope("POST", path, headers)
    sent = {"body": False}
    seen: dict = {}

    async def receive():
        if not sent["body"]:
            sent["body"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        if message["type"] == "http.response.start":
            seen["post_status"] = message["status"]
        elif message["type"] == "http.response.body" and "read_status" not in seen:
            scan_id = json.loads(message["body"])["scan_id"]
            status, _ = await _call(app, "GET", f"{path}/{scan_id}/status", headers)
            seen["read_status"] = status

    await app(scope, receive, send)
    return seen


def test_a_queued_scan_is_readable_the_moment_the_202_is_sent(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    headers = {"origin": ORIGIN, "x-csrf-token": h["X-CSRF-Token"],
               "cookie": f"{COOKIE_NAME}={cl.cookies.get(COOKIE_NAME)}",
               "content-type": "application/json", "idempotency-key": "readable-0001"}
    seen = asyncio.run(_post_then_read_at_response(cl.app, f"/v1/projects/{pid}/scans", headers,
                                                   json.dumps({"asset_id": aid}).encode()))
    assert seen["post_status"] == 202
    assert seen["read_status"] == 200, "the 202 named a scan the very next read could not find"


def _conn_dependants(dependant):  # type: ignore[no-untyped-def]
    for sub in dependant.dependencies:
        yield sub
        yield from _conn_dependants(sub)


def test_every_route_takes_the_connection_in_the_function_scope(env):  # noqa: F811
    """The scope decides both when the exit runs and the dependency cache key.

    A call site left on the default commits after the response and, because the scope is part of the cache key,
    opens a second connection for that request instead of sharing the one the principal resolved. So the rule is
    checked over the real app rather than trusted route by route.
    """
    cl, _ = env[2]("a")
    seen = 0
    for route in cl.app.routes:
        if not isinstance(route, APIRoute):
            continue
        for dependant in _conn_dependants(route.dependant):
            if getattr(dependant.call, "__name__", "") != CONN_DEP_NAME:
                continue
            seen += 1
            assert dependant.scope == "function", f"{route.path} takes the connection in the request scope"
    assert seen, "no route takes the connection through conn_dep any more; this check would pass on nothing"
