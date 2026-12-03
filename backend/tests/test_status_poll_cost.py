"""What one status poll costs (round five, item 1: measure before changing anything).

The status route answers ``coverage`` from the same digest-checked report body that /report and /export serve, so a
poll reads the whole stored body, hashes it and parses it to read one field. That is a deliberate correctness choice
(status can never show a number no other route would serve); this module measures what it costs rather than guessing:
statements per poll, bytes read and hashed per poll, and the time the hash and the parse take, at two report sizes.

The numbers are asserted only where they are structural: the statement count does not grow with the report, and the
whole body is hashed once per poll. Wall-clock times are measured and printed, never asserted.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import time
from typing import Any

from sqlalchemy import event, text
from tests.helpers import seed_report
from tests.test_pagination import _run, env  # noqa: F401  the API world and the run seeder this module drives

SMALL, MIDDLE, LARGE = 25, 400, 1600
# Every request pays its own plumbing (account lookup, project scope); the report read is one statement of it.
MAX_STATEMENTS = 10
POLLS = 20


def _finding(i: int) -> dict[str, Any]:
    """One entry shaped like the ones the publish step writes, including one evidence entry."""
    loc = {"path": f"src/module{i % 7}/handler{i}.js", "start_line": i + 1, "end_line": i + 3}
    evidence = {"id": f"00000000-0000-0000-0000-{i:012d}", "locator": loc, "content_digest": "a" * 64, "source_kind": "tool_observation"}
    return {
        "finding_id": f"10000000-0000-0000-0000-{i:012d}",
        "occurrence_id": f"20000000-0000-0000-0000-{i:012d}",
        "fingerprint": hashlib.sha256(str(i).encode()).hexdigest(),
        "weakness_id": f"WK-{i % 3 + 1:03d}",
        "validation_state": "validated",
        "locator": loc,
        "evidence_digest": "b" * 64,
        "merged_observations": 1,
        "severity": "medium",
        "confidence": "high",
        "priority": "p2",
        "needs_review": False,
        "lifecycle": "new",
        "evidence": [evidence],
        "suggested_resolution": "Escape the value before it reaches the query builder.",
    }


def _payload(run_id: str, scan_id: str, n: int) -> dict[str, Any]:
    """A report body with ``n`` findings, shaped like the one the pipeline publishes."""
    return {
        "schema_version": 1,
        "run_id": run_id,
        "scan_id": scan_id,
        "status": "completed",
        "generated_at": "2026-12-03T12:00:00+00:00",
        "snapshot_digest": "c" * 64,
        "scopes": [{"scope_id": str(run_id), "asset_id": str(run_id), "perspective": "source"}],
        "findings": [_finding(i) for i in range(n)],
        "coverage": {
            "counts": {"completed": 18, "not_applicable": 2},
            "records": [
                {"check_id": f"check-{i:02d}", "state": "completed", "reason": None, "eligible_count": 12, "reviewed_count": 12}
                for i in range(20)
            ],
        },
        "not_applicable": [],
        "exclusions": [],
        "comparison": None,
        "limitations": ["no model analysis: deterministic rules only"],
        "partial": False,
        "code_index": {"files": n, "edges": n * 2, "unresolved": 0},
    }


def _seeded(eng, client, headers, n: int) -> tuple[str, str]:
    """A project with one completed run holding ``n`` findings, and a published report for it."""
    pid = client.post("/v1/projects", json={"name": "p"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    scan = _run(eng, pid, aid, n)
    with eng.begin() as conn:
        run_id = str(conn.execute(text("SELECT id FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one())
        seed_report(conn, pid, run_id, _payload(run_id, scan, n))
    return pid, scan


def _statements(eng, call):
    seen: list[str] = []
    listener = lambda conn, cur, stmt, *_: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        result = call()
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    return result, seen


def _hashed(call):
    """Run ``call`` and record the size of every sha256 input it hashes."""
    import tracex.modules.reviews.report as report_module

    sizes: list[int] = []
    real = hashlib.sha256

    def counting(data: bytes = b"") -> Any:
        sizes.append(len(data))
        return real(data)

    report_module.hashlib.sha256 = counting  # type: ignore[assignment]  the module attribute the route reaches
    try:
        result = call()
    finally:
        report_module.hashlib.sha256 = real
    return result, sizes


def _measure(eng, client, pid: str, scan: str) -> dict[str, Any]:
    url = f"/v1/projects/{pid}/scans/{scan}/status"
    first = client.get(url)
    assert first.status_code == 200, first.text
    assert first.json()["coverage"] is not None  # the field the body is read for
    with eng.connect() as conn:
        body = conn.execute(
            text("SELECT payload_ref FROM reports WHERE run_id=(SELECT id FROM review_runs WHERE project_id=:p)"), {"p": pid}
        ).scalar_one()
    body_bytes = len(body) - len("inline:")
    r, seen = _statements(eng, lambda: client.get(url))
    assert r.status_code == 200
    _, sizes = _hashed(lambda: client.get(url))
    timings = []
    for _ in range(POLLS):
        started = time.perf_counter()
        assert client.get(url).status_code == 200
        timings.append((time.perf_counter() - started) * 1000)
    stored = body[len("inline:") :]
    started = time.perf_counter()
    for _ in range(POLLS):
        assert hashlib.sha256(stored.encode()).hexdigest()
        json.loads(stored).get("coverage")
    digest_and_parse_ms = (time.perf_counter() - started) / POLLS * 1000
    return {
        "findings": None,
        "statements": len(seen),
        "body_bytes": body_bytes,
        "hashed_bytes": sum(sizes),
        "largest_hash": max(sizes),
        "poll_ms_median": statistics.median(timings),
        "hash_and_parse_ms": digest_and_parse_ms,
    }


def test_a_status_poll_reads_and_hashes_the_whole_report(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    rows = []
    for n in (SMALL, MIDDLE, LARGE):
        pid, scan = _seeded(eng, client, headers, n)
        row = _measure(eng, client, pid, scan)
        row["findings"] = n
        rows.append(row)
    print(f"\nstatus poll cost (median of {POLLS} polls):")
    print(f"{'findings':>8} {'body bytes':>11} {'statements':>10} {'hashed/poll':>12} {'poll ms':>8} {'hash+parse ms':>14}")
    for r in rows:
        print(
            f"{r['findings']:>8} {r['body_bytes']:>11} {r['statements']:>10} {r['hashed_bytes']:>12} "
            f"{r['poll_ms_median']:>8.2f} {r['hash_and_parse_ms']:>14.3f}"
        )
    small, large = rows[0], rows[-1]
    # The report read is one statement of the poll and does not grow with the report.
    assert small["statements"] == large["statements"] <= MAX_STATEMENTS
    # The whole stored body is hashed on every poll: the largest hash is the body, not a page of it.
    for r in rows:
        assert r["largest_hash"] == r["body_bytes"], f"{r['largest_hash']} hashed of a {r['body_bytes']}-byte body"
    # So the bytes one poll moves grow with the report, which is the cost this measurement exists to name.
    assert large["body_bytes"] > 5 * small["body_bytes"]
    assert large["hashed_bytes"] > 5 * small["hashed_bytes"]


def test_a_poll_without_a_report_does_not_read_one(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid = client.post("/v1/projects", json={"name": "p"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    scan = _run(eng, pid, aid, SMALL)  # a finished run that never published a report
    url = f"/v1/projects/{pid}/scans/{scan}/status"
    r, seen = _statements(eng, lambda: client.get(url))
    assert r.status_code == 200 and r.json()["coverage"] is None
    _, sizes = _hashed(lambda: client.get(url))
    # Nothing to hash: the poll hashes no stored body, so the cost is the report lookup alone.
    assert max(sizes, default=0) < 1024
    assert len(seen) <= MAX_STATEMENTS
