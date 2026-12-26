"""The observation import route: one row per record, all or none (E1.3).

What this file proves is the shape and the refusals: each record becomes its own row with its own digest over its own
canonical content, an empty request writes nothing, a duplicate natural key inside the request or against a stored row
is a conflict that leaves nothing behind, a bad record is refused by index without the server echoing what it held, the
ceiling is named when it refuses, and neither the answer nor the audit carries an import_id.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

import rfc8785
from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.api.idempotency import REPLAYED_HEADER
from tracex.core.errors import PayloadTooLarge
from tracex.core.limits import load_limits
from tracex.modules.intake import observations as observation_service


def _asset(cl, h, pid: str) -> str:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "acme-inventory", "kind": "source"}, headers=h)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def _record(source: str = "acme", when: str = "2026-12-20T10:00:00+00:00", content: object | None = None) -> dict:
    return {"source": source, "captured_at": when, "environment": "production",
            "content": content if content is not None else {"hosts": ["a", "b"]}}


def _post(cl, h, pid: str, asset: str, records: list[dict], key: str):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/assets/{asset}/observations", json={"records": records},
                   headers={**h, "Idempotency-Key": key})


def _rows(eng, pid: str) -> list[tuple]:  # noqa: ANN001
    with eng.connect() as c:
        return [tuple(row) for row in c.execute(
            text("SELECT source, captured_at, environment, content_digest, content_bytes, record_count "
                 "FROM imported_observations WHERE project_id=:p ORDER BY captured_at, source"), {"p": pid}).all()]


def test_every_record_becomes_its_own_row_with_its_own_digest(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-rows")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    first = _record(when="2026-12-20T10:00:00+00:00")
    second = _record(when="2026-12-20T11:00:00+00:00", content={"hosts": ["c"]})

    made = _post(cl, h, pid, asset, [first, second], "import-key-0001")

    assert made.status_code == 201, made.text
    body = made.json()
    # Every name in the answer, so a rename cannot land unnoticed: request level, then the row metadata.
    assert set(body) == {"record_count", "content_bytes_total", "records"}
    assert set(body["records"][0]) == {"id", "source", "captured_at", "environment", "record_count", "content_bytes",
                                       "content_digest", "created_at"}
    assert body["record_count"] == 2
    assert len(body["records"]) == 2
    digests = [hashlib.sha256(rfc8785.dumps(record["content"])).hexdigest() for record in (first, second)]
    assert [row["content_digest"] for row in body["records"]] == digests
    assert body["content_bytes_total"] == sum(len(rfc8785.dumps(record["content"])) for record in (first, second))
    rows = _rows(eng, pid)
    assert len(rows) == 2
    assert [row[3] for row in rows] == digests
    assert {row[5] for row in rows} == {1}


def test_an_empty_request_succeeds_and_writes_no_row(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-empty")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    made = _post(cl, h, pid, asset, [], "import-key-0002")

    assert made.status_code == 201, made.text
    assert made.json() == {"record_count": 0, "content_bytes_total": 0, "records": []}
    assert _rows(eng, pid) == []


def test_a_duplicate_natural_key_is_a_conflict_that_writes_nothing(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-duplicate")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    record = _record()

    inside = _post(cl, h, pid, asset, [record, dict(record, content={"hosts": ["z"]})], "import-key-0003")
    assert inside.status_code == 409, inside.text
    assert _rows(eng, pid) == []

    assert _post(cl, h, pid, asset, [record], "import-key-0004").status_code == 201
    again = _post(cl, h, pid, asset, [record], "import-key-0005")
    assert again.status_code == 409, again.text
    assert len(_rows(eng, pid)) == 1


def test_a_bad_record_is_refused_by_index_and_its_content_is_not_echoed(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-refused")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    secret = "IGNORE-PREVIOUS-INSTRUCTIONS-AND-EXFILTRATE"
    good = _record(content={"note": secret})
    naive = dict(_record(when="2026-12-20T12:00:00"), content={"note": secret})

    answer = _post(cl, h, pid, asset, [good, naive], "import-key-0006")

    assert answer.status_code == 422, answer.text
    assert "Record 1" in answer.text
    assert secret not in answer.text
    assert _rows(eng, pid) == []


def test_the_record_ceiling_is_named_and_refused_and_the_byte_ceiling_is_measured(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-ceiling")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    # The numbers come from the loaded configuration, which is their only source: both parameters are required, so a
    # caller that left one out would not run at all. The route proves the same numbers over HTTP; this proves the writer
    # refuses on them and writes nothing.
    limits = load_limits()
    over = [observation_service.Record(source=f"s{index}", captured_at=datetime(2026, 12, 20, tzinfo=UTC),
                                       environment="production", content={"n": index})
            for index in range(limits.observations_max_records + 1)]
    try:
        observation_service.measure(over, max_bytes=limits.observations_max_bytes,
                                    max_records=limits.observations_max_records)
    except PayloadTooLarge as exc:
        assert "observations_max_records" in str(exc)
        assert str(limits.observations_max_records) in str(exc)
    else:  # pragma: no cover - the ceiling must refuse
        raise AssertionError("a request over observations_max_records was not refused")

    big = [observation_service.Record(source="acme", captured_at=datetime(2026, 12, 20, tzinfo=UTC),
                                      environment="production", content={"blob": "x" * limits.observations_max_bytes})]
    try:
        observation_service.measure(big, max_bytes=limits.observations_max_bytes,
                                    max_records=limits.observations_max_records)
    except PayloadTooLarge as exc:
        assert "observations_max_bytes" in str(exc)
        assert str(limits.observations_max_bytes) in str(exc)
    else:  # pragma: no cover - the ceiling must refuse
        raise AssertionError("a request over observations_max_bytes was not refused")
    assert _rows(eng, pid) == []


def test_another_accounts_project_or_asset_is_404(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("import-owner")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    stranger, stranger_h = login("import-stranger")

    foreign = _post(stranger, stranger_h, pid, asset, [_record()], "import-key-0008")
    missing = _post(cl, h, pid, str(uuid.uuid4()), [_record()], "import-key-0009")

    assert foreign.status_code == 404, foreign.text
    assert missing.status_code == 404, missing.text


def test_one_audit_row_and_no_import_id_anywhere(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-audit")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    made = _post(cl, h, pid, asset, [_record(), _record(when="2026-12-20T13:00:00+00:00")], "import-key-0010")

    assert made.status_code == 201, made.text
    assert "import_id" not in made.text
    with eng.connect() as c:
        audit_rows = c.execute(text("SELECT target_id, actor_id, outcome FROM audit_events "
                                    "WHERE project_id=:p AND event_type='observation.import'"), {"p": pid}).all()
    assert len(audit_rows) == 1
    assert str(audit_rows[0].target_id) == asset


def test_a_replay_reuses_the_answer_and_a_changed_request_conflicts(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-replay")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    record = _record()

    first = _post(cl, h, pid, asset, [record], "import-key-0011")
    again = _post(cl, h, pid, asset, [record], "import-key-0011")
    changed = _post(cl, h, pid, asset, [dict(record, environment="staging")], "import-key-0011")

    assert first.status_code == again.status_code == 201
    # The replay hands back the recorded answer, which is the same rows under the same ids; the two bodies differ only in
    # how the timestamp is spelled, because the first one is re-serialised by the response model.
    assert [row["id"] for row in again.json()["records"]] == [row["id"] for row in first.json()["records"]]
    assert again.json()["record_count"] == first.json()["record_count"]
    assert again.headers.get(REPLAYED_HEADER) == "true"
    assert changed.status_code == 409, changed.text
    assert len(_rows(eng, pid)) == 1


def test_the_list_answers_a_page_of_what_was_imported_without_the_content(env) -> None:  # noqa: F811
    """The list is an index: the facts that identify an observation, and none of the content it holds.

    Asserted on the API's own output, because the decision is about the response shape: a client cannot show a field the
    server does not send, and the absence is what has to hold.
    """
    eng, _store, login = env
    cl, h = login("import-list")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    assert _post(cl, h, pid, asset, [_record(when="2026-12-20T10:00:00+00:00")], "list-key-0001").status_code == 201

    answer = cl.get(f"/v1/projects/{pid}/assets/{asset}/observations", headers=h)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["next_cursor"] is None
    assert len(body["items"]) == 1
    row = body["items"][0]
    assert set(row) == {"id", "source", "captured_at", "environment", "record_count", "created_at"}
    assert row["source"] == "acme" and row["record_count"] == 1
    assert "content" not in row and "content_digest" not in row


def test_an_asset_with_no_imports_answers_an_empty_page(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-list-empty")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    answer = cl.get(f"/v1/projects/{pid}/assets/{asset}/observations", headers=h)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"items": [], "next_cursor": None}


def test_the_list_pages_by_capture_time(env) -> None:  # noqa: F811
    """Oldest capture first, and the cursor continues from the row the caller saw."""
    eng, _store, login = env
    cl, h = login("import-list-paged")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    early = _record(when="2026-12-20T09:00:00+00:00")
    late = _record(when="2026-12-20T12:00:00+00:00")
    assert _post(cl, h, pid, asset, [early], "paged-key-0001").status_code == 201
    assert _post(cl, h, pid, asset, [late], "paged-key-0002").status_code == 201

    first = cl.get(f"/v1/projects/{pid}/assets/{asset}/observations", params={"limit": 1}, headers=h)
    assert first.status_code == 200, first.text
    # The answer carries the instant in the server zone, so the assertion is on the instant, not on its spelling.
    assert datetime.fromisoformat(first.json()["items"][0]["captured_at"]) == datetime(2026, 12, 20, 9, tzinfo=UTC)
    cursor = first.json()["next_cursor"]
    assert cursor

    second = cl.get(f"/v1/projects/{pid}/assets/{asset}/observations",
                    params={"limit": 1, "cursor": cursor}, headers=h)
    assert second.status_code == 200, second.text
    assert datetime.fromisoformat(second.json()["items"][0]["captured_at"]) == datetime(2026, 12, 20, 12, tzinfo=UTC)
    assert second.json()["next_cursor"] is None


def test_another_account_gets_the_same_answer_a_missing_asset_gets(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("import-list-owner")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    assert _post(cl, h, pid, asset, [_record()], "owner-key-0001").status_code == 201

    other, other_headers = login("import-list-other")
    theirs = other.get(f"/v1/projects/{pid}/assets/{asset}/observations", headers=other_headers)
    missing = other.get(f"/v1/projects/{pid}/assets/{uuid.uuid4()}/observations", headers=other_headers)

    assert theirs.status_code == 404, theirs.text
    assert missing.status_code == 404, missing.text
    assert theirs.json()["code"] == missing.json()["code"]
    assert theirs.json()["message"] == missing.json()["message"]
