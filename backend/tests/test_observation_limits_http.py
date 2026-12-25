"""The observation import's bounds as HTTP behaviour, not as a module call (E1.3).

Four properties the final integration has to prove, and only one of them can pass at this head. The other three need
the limits settings and the route's own 12 MiB raw-stream cap to land first: until they do, the envelope refuses any
body over `max_json_body_bytes` (1 MiB) before this route sees it, which is the contradiction this file exists to keep
visible. They are marked strict xfail with the missing dependency named, so the day it lands they fail loudly instead of
passing quietly.
"""

from __future__ import annotations

import pytest
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.core.limits import load_limits

MIB = 1024 * 1024
SETTINGS_MISSING = ("needs the observation limits in configs/limits.json and core/limits.py plus this route's own 12 MiB "
                    "raw-stream cap; until then the 1 MiB envelope refuses the request before the route sees it")


def _asset(cl, h, pid: str) -> str:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "acme-inventory", "kind": "source"}, headers=h)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def _post(cl, h, pid: str, asset: str, records: list[dict], key: str):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/assets/{asset}/observations", json={"records": records},
                   headers={**h, "Idempotency-Key": key})


def _record(size: int, when: str = "2026-12-20T10:00:00+00:00") -> dict:
    return {"source": "acme", "captured_at": when, "environment": "production", "content": {"blob": "x" * size}}


@pytest.mark.xfail(strict=True, reason=SETTINGS_MISSING)
def test_a_raw_body_below_the_route_cap_reaches_the_writer(env) -> None:  # noqa: F811
    """A 2 MiB body is under the route's 12 MiB cap and under the 10 MiB content ceiling, so it must be stored."""
    _eng, _store, login = env
    cl, h = login("import-raw-2mib")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    answer = _post(cl, h, pid, asset, [_record(2 * MIB)], "import-raw-key-0001")

    assert answer.status_code == 201, answer.text
    assert answer.json()["record_count"] == 1


@pytest.mark.xfail(strict=True, reason=SETTINGS_MISSING)
def test_cleaned_content_over_the_content_ceiling_is_refused(env) -> None:  # noqa: F811
    """11 MiB of cleaned content is over observations_max_bytes (10 MiB) and under the 12 MiB raw cap."""
    _eng, _store, login = env
    cl, h = login("import-over-content")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    answer = _post(cl, h, pid, asset, [_record(11 * MIB)], "import-raw-key-0002")

    assert answer.status_code == 413, answer.text
    assert "observations_max_bytes" in answer.text


@pytest.mark.xfail(strict=True, reason=SETTINGS_MISSING)
def test_more_records_than_the_ceiling_is_refused(env) -> None:  # noqa: F811
    """10,001 records is over observations_max_records (10,000); the body is around 1.2 MiB."""
    _eng, _store, login = env
    cl, h = login("import-over-records")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    records = [{"source": f"s{index}", "captured_at": f"2026-12-20T{index // 60:02d}:{index % 60:02d}:00+00:00",
                "environment": "production", "content": {"n": index}} for index in range(10_001)]

    answer = _post(cl, h, pid, asset, records, "import-raw-key-0003")

    assert answer.status_code == 413, answer.text
    assert "observations_max_records" in answer.text


def test_another_inline_route_still_refuses_a_body_over_the_envelope(env) -> None:  # noqa: F811
    """The exception is scoped to this route: an ordinary inline route keeps the 1 MiB envelope bound."""
    _eng, _store, login = env
    cl, h = login("import-envelope-others")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]

    answer = cl.patch(f"/v1/projects/{pid}", json={"name": "x" * (2 * MIB)},
                      headers={**h, "Idempotency-Key": "import-raw-key-0004"})

    assert answer.status_code == 413, answer.text
    assert answer.json()["code"] == "limit_exceeded"
    assert load_limits().max_json_body_bytes < 2 * MIB
