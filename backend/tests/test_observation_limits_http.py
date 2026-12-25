"""The observation import's bounds as HTTP behaviour, not as a module call (E1.3).

Four properties the final integration proves over the wire: a body under the route's raw cap reaches the writer, cleaned
content over the content ceiling is refused by the writer, more records than the record ceiling is refused by the
writer, another inline route keeps the 1 MiB envelope bound, and a raw body over the route's own cap is refused by the
envelope naming that cap.

Three separate limits, never one: the raw request body (12 MiB, refused at the envelope before anything parses), the
cleaned canonical content (10 MiB, measured by the writer), and the record count (10,000, counted by the writer). A body
under 12 MiB carrying 11 MiB of content is refused for its content; a body over 12 MiB never reaches the writer at all.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.core.limits import load_limits

MIB = 1024 * 1024


def _asset(cl, h, pid: str) -> str:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "acme-inventory", "kind": "source"}, headers=h)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def _post(cl, h, pid: str, asset: str, records: list[dict], key: str):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/assets/{asset}/observations", json={"records": records},
                   headers={**h, "Idempotency-Key": key})


def _record(size: int, when: str = "2026-12-20T10:00:00+00:00") -> dict:
    return {"source": "acme", "captured_at": when, "environment": "production", "content": {"blob": "x" * size}}


def test_a_raw_body_below_the_route_cap_reaches_the_writer(env) -> None:  # noqa: F811
    """A 2 MiB body is over the 1 MiB envelope bound, under the route's 12 MiB cap and under the 10 MiB content ceiling."""
    _eng, _store, login = env
    cl, h = login("import-raw-2mib")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    answer = _post(cl, h, pid, asset, [_record(2 * MIB)], "import-raw-key-0001")

    assert answer.status_code == 201, answer.text
    assert answer.json()["record_count"] == 1


def test_cleaned_content_over_the_content_ceiling_is_refused(env) -> None:  # noqa: F811
    """11 MiB of cleaned content is over observations_max_bytes (10 MiB) and under the 12 MiB raw cap."""
    _eng, _store, login = env
    cl, h = login("import-over-content")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().observations_max_bytes

    answer = _post(cl, h, pid, asset, [_record(11 * MIB)], "import-raw-key-0002")

    assert answer.status_code == 413, answer.text
    body = answer.json()
    assert body["code"] == "limit_exceeded"
    assert "observations_max_bytes" in body["message"]
    assert str(cap) in body["message"]
    assert body["retryable"] is False
    assert body["request_id"]


def test_more_records_than_the_ceiling_is_refused(env) -> None:  # noqa: F811
    """10,001 records is over observations_max_records (10,000); the body is around 1.2 MiB.

    Every timestamp is a real instant: one base time plus a minute per record, so each record passes validation and the
    only ceiling the request can meet is the record count. A generated clock time (``index // 60`` as the hour) is
    invalid past index 1440 and the request would be refused 422 for its timestamps before the count was ever measured.
    """
    _eng, _store, login = env
    cl, h = login("import-over-records")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    base = datetime(2026, 12, 20, tzinfo=UTC)
    records = [{"source": f"s{index}", "captured_at": (base + timedelta(minutes=index)).isoformat(),
                "environment": "production", "content": {"n": index}} for index in range(10_001)]

    answer = _post(cl, h, pid, asset, records, "import-raw-key-0003")

    assert answer.status_code == 413, answer.text
    body = answer.json()
    assert body["code"] == "limit_exceeded"
    assert "observations_max_records" in body["message"]
    assert str(load_limits().observations_max_records) in body["message"]
    assert body["retryable"] is False


def test_a_raw_body_over_the_route_cap_is_refused_by_the_envelope_naming_that_cap(env) -> None:  # noqa: F811
    """A body over observations_max_request_bytes (12 MiB) never parses: the envelope refuses it and names its own key.

    This is the case that keeps the raw cap a third limit rather than the content ceiling under another name: the body is
    refused for its size before any record is measured, and the sentence names the entry cap, not the content ceiling.
    """
    _eng, _store, login = env
    cl, h = login("import-over-raw")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().observations_max_request_bytes

    answer = _post(cl, h, pid, asset, [_record(cap)], "import-raw-key-0005")

    assert answer.status_code == 413, answer.text
    body = answer.json()
    assert body["code"] == "limit_exceeded"
    assert "observations_max_request_bytes" in body["message"]
    assert str(cap) in body["message"]
    assert "observations_max_bytes" not in body["message"]
    assert body["retryable"] is False


def test_another_inline_route_still_refuses_a_body_over_the_envelope(env) -> None:  # noqa: F811
    """The exception is scoped to this route: an ordinary inline route keeps the 1 MiB envelope bound."""
    _eng, _store, login = env
    cl, h = login("import-envelope-others")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]

    answer = cl.patch(f"/v1/projects/{pid}", json={"name": "x" * (2 * MIB)},
                      headers={**h, "Idempotency-Key": "import-raw-key-0004"})

    assert answer.status_code == 413, answer.text
    assert answer.json()["code"] == "limit_exceeded"
    assert answer.json()["message"] == "Request body is too large."
    assert load_limits().max_json_body_bytes < 2 * MIB
