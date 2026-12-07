"""A 204 goes out with an empty body, which is the only shape uvicorn will send for it.

`JSONResponse(status_code=204, content=None)` renders the body b"null" and sets no content-length. uvicorn treats a
204 as a zero-length response, so those four bytes raised `RuntimeError: Response content longer than Content-Length`
inside the send path on every login: the client still got the 204 and its Set-Cookie, the connection was killed behind
it, and the exception in the log is what made one CI run unreadable. The same two lines were on logout and on the
model-connection delete.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from tests.test_api_flow import ORIGIN, env  # noqa: F401

from tracex.security.session_policy import COOKIE_NAME

API_DIR = Path(__file__).resolve().parents[1] / "src" / "tracex" / "api"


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


async def _exchange(app, method: str, path: str, headers: dict[str, str], body: bytes = b"") -> dict:
    """One request through the real ASGI app, keeping every message it sends."""
    scope = _scope(method, path, headers)
    sent = {"body": False}
    seen: dict = {"messages": []}

    async def receive():
        if not sent["body"]:
            sent["body"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        seen["messages"].append(message)
        if message["type"] == "http.response.start":
            seen["status"] = message["status"]
            seen["headers"] = {name.decode().lower(): value.decode() for name, value in message["headers"]}
        elif message["type"] == "http.response.body":
            seen["body"] = seen.get("body", b"") + message.get("body", b"")

    await app(scope, receive, send)
    return seen


def _assert_no_body_on_a_204(seen: dict) -> None:
    assert seen["status"] == 204, seen.get("status")
    assert seen.get("body", b"") == b"", (
        "a 204 must carry no body: uvicorn declares it zero-length and raises 'Response content longer than "
        f"Content-Length' on anything else, which is what happened here ({seen.get('body')!r})")


def test_a_login_answers_204_with_an_empty_body_and_a_working_cookie(env):  # noqa: F811
    eng, _, login = env
    cl, _ = login("a")
    email, password = "login-204@example.test", "a long enough password"
    assert cl.post("/auth/register", json={"email": email, "password": password},
                    headers={"Origin": ORIGIN}).status_code == 201

    seen = asyncio.run(_exchange(cl.app, "POST", "/auth/login", {"origin": ORIGIN, "content-type": "application/json"},
                                 json.dumps({"email": email, "password": password}).encode()))
    _assert_no_body_on_a_204(seen)
    cookie = seen["headers"].get("set-cookie", "")
    assert cookie.startswith(f"{COOKIE_NAME}="), "the login still signs the caller in"
    token = cookie.split(";", 1)[0].split("=", 1)[1]

    cl.cookies.set(COOKIE_NAME, token)
    assert cl.get("/v1/session").status_code == 200


def test_a_logout_answers_204_with_an_empty_body(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    seen = asyncio.run(_exchange(cl.app, "POST", "/v1/logout",
                                 {"origin": ORIGIN, "x-csrf-token": h["X-CSRF-Token"],
                                  "cookie": f"{COOKIE_NAME}={cl.cookies.get(COOKIE_NAME)}"}))
    _assert_no_body_on_a_204(seen)
    assert "set-cookie" in seen["headers"], "the logout still clears the cookie"


def test_no_api_module_builds_a_204_out_of_a_json_response() -> None:
    """The two lines above were three routes, and the class of fault is cheap to keep out."""
    offenders = sorted(path.name for path in API_DIR.glob("*.py") if "JSONResponse(status_code=204" in path.read_text())
    assert not offenders, f"a 204 built from JSONResponse carries the body b'null': {offenders}"
