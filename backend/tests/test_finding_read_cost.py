"""Reading one finding costs the same whether the run holds a few findings or thousands.

``get_finding`` used to read every occurrence of the run and then pick the one asked for in Python, so the route's
cost grew with the size of the run and its evidence queries grew with it too. The finding id is now part of the query,
so the route reads one occurrence and its evidence.
"""

from __future__ import annotations

from sqlalchemy import event
from tests.test_pagination import _run, env  # noqa: F401  the API world and the run seeder this module drives

FINDINGS = 25
# One scan read, one occurrence query and one evidence query, plus whatever the request plumbing needs.
MAX_STATEMENTS = 6
# The list page reads its occurrences and its evidence once each, so the count does not grow with the page.
MAX_PAGE_STATEMENTS = 8


def _project(client, headers) -> tuple[str, str]:
    pid = client.post("/v1/projects", json={"name": "p"}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    return pid, aid


def _statements(eng, call):
    seen: list[str] = []
    listener = lambda conn, cur, stmt, *_: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        result = call()
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    return result, seen


def test_one_finding_is_read_with_one_query_not_with_the_whole_run(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid, aid = _project(client, headers)
    scan = _run(eng, pid, aid, FINDINGS)
    items = client.get(f"/v1/projects/{pid}/scans/{scan}/findings?limit=200").json()["items"]
    assert len(items) == FINDINGS
    target = items[len(items) // 2]
    r, seen = _statements(eng, lambda: client.get(f"/v1/projects/{pid}/scans/{scan}/findings/{target['finding_id']}"))
    assert r.status_code == 200 and r.json()["finding_id"] == target["finding_id"]
    assert len(seen) <= MAX_STATEMENTS, f"{len(seen)} statements to read one finding out of {FINDINGS}"
    # The filter is in the query, not a Python loop over the run: the statement that reads occurrences names the id.
    assert any("finding_id" in s and "finding_occurrences" in s for s in seen)


def test_an_unknown_finding_is_not_found_without_reading_the_run(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid, aid = _project(client, headers)
    scan = _run(eng, pid, aid, FINDINGS)
    r, seen = _statements(eng, lambda: client.get(f"/v1/projects/{pid}/scans/{scan}/findings/{'0' * 8}-0000-0000-0000-000000000000"))
    assert r.status_code == 404
    assert len(seen) <= MAX_STATEMENTS


def test_a_page_of_findings_reads_its_evidence_in_one_query(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid, aid = _project(client, headers)
    scan = _run(eng, pid, aid, FINDINGS)
    r, seen = _statements(eng, lambda: client.get(f"/v1/projects/{pid}/scans/{scan}/findings?limit=200"))
    items = r.json()["items"]
    assert r.status_code == 200 and len(items) == FINDINGS
    # Every occurrence on the page really has evidence, so a query that skipped them would show up as an empty list.
    assert all(item["evidence"] for item in items)
    evidence_statements = [s for s in seen if "finding_evidence" in s]
    assert len(evidence_statements) == 1, (
        f"{len(evidence_statements)} evidence statements for a page of {FINDINGS} findings")
    assert len(seen) <= MAX_PAGE_STATEMENTS, f"{len(seen)} statements to list {FINDINGS} findings"
