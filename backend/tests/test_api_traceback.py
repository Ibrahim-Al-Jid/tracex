"""An unhandled exception in the API keeps its traceback, and the line it lands in carries no secret.

Two failures in one CI run could not be diagnosed from the artifact: the log line named the exception type and threw
the stack away, so a RuntimeError on a scan POST and one on a login read the same and neither could be reproduced.
The stack is kept now. What is scrubbed is the same text every other line is scrubbed with: the request's cookie, a
provider key shape, and any value the code declared with ``protect``.
"""
from __future__ import annotations

import io
import json
import logging

import pytest
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401

from tracex.infrastructure.observability import logging as obslog
from tracex.modules.reviews import service as reviews
from tracex.security.session_policy import COOKIE_NAME

KEY_IN_MESSAGE = "sk-proj-abcdefghijklmnop1234"  # a shape no log line may carry


@pytest.fixture()
def log_lines():  # type: ignore[no-untyped-def]
    """The API's own JSON lines, written by the formatter and the record factory the process installs."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    buf = io.StringIO()
    obslog.configure_logging("INFO", stream=buf)
    try:
        yield buf
    finally:
        root.handlers[:], root.level = handlers, level


def _unhandled(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError(f"publication failed while holding {KEY_IN_MESSAGE}")

    monkeypatch.setattr(reviews, "create", boom)


def _line_with(buf: io.StringIO, message: str) -> dict:
    for line in buf.getvalue().splitlines():
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if payload.get("msg") == message:
            return payload
    raise AssertionError(f"no {message!r} line was written; got:\n{buf.getvalue()}")


def test_an_unhandled_exception_logs_its_traceback_and_no_secret(env, monkeypatch, log_lines):  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid, aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    token = cl.cookies.get(COOKIE_NAME)
    _unhandled(monkeypatch)

    response = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**h, "Idempotency-Key": "boom-0001"})
    assert response.status_code == 500, response.text

    line = _line_with(log_lines, "unhandled error")
    assert line["exc_type"] == "RuntimeError"
    trace = line["traceback"]
    assert "Traceback (most recent call last)" in trace, "the stack is the thing that was missing"
    assert "test_api_traceback.py" in trace, "the frames name where it was raised"
    assert "boom" in trace, "the raising frame is named"
    # Nothing secret travels with it: not the key the exception carried, not the session cookie the request carried.
    assert KEY_IN_MESSAGE not in json.dumps(line)
    assert token not in json.dumps(line)
    assert "publication failed while holding" in trace, "the message is kept, so a driver's own words survive"
