"""Z1: the artifact inventory endpoint reads what a scan stored, for the caller's project only.

The rows this reads are written by the scan itself (`modules/code_intelligence/persist.py`); the tests seed them
directly so the endpoint is tested without running an analyser, and one case checks the two empty answers apart:
no snapshot (nothing has read the version) and a snapshot with no indexed file (a run read it and indexed nothing).
"""

from __future__ import annotations

import json

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401

from tracex.modules.inventory import service as inventory_service

DIGEST = "c" * 64


def seed(engine, project_id, artifact_version_id, files, digest=DIGEST, exclusions=None):
    """One snapshot of a version plus its indexed files, the way a publishing scan leaves them."""
    with engine.begin() as c:
        snapshot_id = c.execute(
            text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest,exclusions) "
                 "VALUES (:p,:a,:d,CAST(:x AS jsonb)) RETURNING id"),
            {"p": project_id, "a": artifact_version_id, "d": digest, "x": json.dumps(exclusions or [])},
        ).scalar_one()
        for path, file_digest, language, state in files:
            c.execute(
                text("INSERT INTO indexed_files(project_id,snapshot_id,path,digest,language,parse_state) "
                     "VALUES (:p,:s,:path,:d,:l,:st)"),
                {"p": project_id, "s": snapshot_id, "path": path, "d": file_digest, "l": language, "st": state},
            )
    return snapshot_id


def project_with_artifact(cl, h, name="p"):
    pid, _, _, fin = setup_project(cl, h, zip_bytes({"app.js": b"require('express')()\n"}))
    return pid, fin.json()["artifact_version_id"]


def inventory(cl, pid, version, query=""):
    return cl.get(f"/v1/projects/{pid}/artifacts/{version}/inventory{query}")


def test_the_endpoint_returns_what_the_scan_stored(env):  # noqa: F811
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    seed(engine, pid, version, [
        ("src/server.js", "a" * 64, "javascript", "parsed"),
        ("package.json", "b" * 64, "json", "parsed"),
        ("src/broken.ts", "d" * 64, "typescript", "failed"),
    ])
    r = inventory(cl, pid, version)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["artifact_version_id"] == version
    assert body["snapshot"]["normalized_digest"] == DIGEST
    assert body["next_cursor"] is None
    # ordered by path, which is the order a keyset cursor walks
    assert [(i["path"], i["digest"], i["language"], i["parse_state"]) for i in body["items"]] == [
        ("package.json", "b" * 64, "json", "parsed"),
        ("src/broken.ts", "d" * 64, "typescript", "failed"),
        ("src/server.js", "a" * 64, "javascript", "parsed"),
    ]
    assert body["exclusions"] == []


def test_another_account_gets_the_same_404_as_a_missing_project(env):  # noqa: F811
    engine, _, login = env
    owner, h_owner = login("a")
    pid, version = project_with_artifact(owner, h_owner)
    seed(engine, pid, version, [("index.js", "a" * 64, "javascript", "parsed")])
    stranger, _ = login("b")
    foreign = inventory(stranger, pid, version)
    missing = stranger.get("/v1/projects/00000000-0000-0000-0000-000000000000/artifacts/"
                           "00000000-0000-0000-0000-000000000000/inventory")
    assert foreign.status_code == missing.status_code == 404
    # indistinguishable: the same body, so the answer does not say whether the project exists
    assert foreign.json()["code"] == missing.json()["code"]


def test_a_version_from_another_project_is_404(env):  # noqa: F811
    engine, _, login = env
    cl, h = login("a")
    pid, _ = project_with_artifact(cl, h)
    other_pid, other_version = project_with_artifact(cl, h)
    seed(engine, other_pid, other_version, [("index.js", "a" * 64, "javascript", "parsed")])
    r = inventory(cl, pid, other_version)
    assert r.status_code == 404, r.text


def test_cursor_walks_every_file_once(env):  # noqa: F811
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    paths = [f"src/f{i}.js" for i in range(5)]
    seed(engine, pid, version, [(p, "a" * 64, "javascript", "parsed") for p in paths])
    seen, pages, cursor = [], 0, None
    while True:
        query = "?limit=2" + (f"&cursor={cursor}" if cursor else "")
        r = inventory(cl, pid, version, query)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["items"]) <= 2
        seen += [item["path"] for item in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
        assert pages < 10
    assert seen == sorted(paths) and pages == 3


def test_a_tampered_or_foreign_cursor_is_refused(env):  # noqa: F811
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    seed(engine, pid, version, [(f"src/f{i}.js", "a" * 64, "javascript", "parsed") for i in range(3)])
    good = inventory(cl, pid, version, "?limit=1").json()["next_cursor"]
    assert good
    assert inventory(cl, pid, version, f"?limit=1&cursor={good[:-2]}AA").status_code == 400
    # a cursor from another version of another project is refused, not replayed
    other_pid, other_version = project_with_artifact(cl, h)
    seed(engine, other_pid, other_version, [(f"src/g{i}.js", "a" * 64, "javascript", "parsed") for i in range(3)])
    foreign = inventory(cl, other_pid, other_version, "?limit=1").json()["next_cursor"]
    assert inventory(cl, pid, version, f"?limit=1&cursor={foreign}").status_code == 400


def test_no_snapshot_yet_is_an_empty_inventory_not_an_error(env):  # noqa: F811
    _, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    r = inventory(cl, pid, version)
    assert r.status_code == 200, r.text
    assert r.json() == {"artifact_version_id": version, "snapshot": None, "items": [], "next_cursor": None,
                        "exclusions": []}


def test_a_snapshot_that_indexed_nothing_is_a_snapshot_with_no_items(env):  # noqa: F811
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    snapshot_id = seed(engine, pid, version, [])
    body = inventory(cl, pid, version).json()
    assert body["snapshot"]["id"] == str(snapshot_id)
    assert body["items"] == [] and body["next_cursor"] is None


def test_the_inventory_says_what_the_scan_excluded_and_why(env):  # noqa: F811
    """The card asks for the exclusions with their reasons: what the view must show next to what it looked at."""
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    seed(engine, pid, version, [("app.js", "a" * 64, "javascript", "parsed")], exclusions=[
        {"path": "vendor/bundle.zip", "reason": "nested_archive_not_opened"},
        {"path": "node_modules/x.js", "reason": "excluded_by_path_rule"},
    ])
    body = inventory(cl, pid, version).json()
    assert body["exclusions"] == [
        {"path": "vendor/bundle.zip", "reason": "nested_archive_not_opened"},
        {"path": "node_modules/x.js", "reason": "excluded_by_path_rule"},
    ]


def test_each_file_carries_the_capabilities_that_apply_to_it(env, monkeypatch):  # noqa: F811
    """Eligibility is the coverage rule itself, so the view and the report cannot disagree about a file."""
    engine, _, login = env
    cl, h = login("a")
    pid, version = project_with_artifact(cl, h)
    seed(engine, pid, version, [
        ("src/server.js", "a" * 64, "javascript", "parsed"),
        ("package-lock.json", "b" * 64, "json", "parsed"),
        ("README.md", "c" * 64, None, "parsed"),
    ])
    items = {i["path"]: i for i in inventory(cl, pid, version).json()["items"]}
    js = items["src/server.js"]["eligible_capabilities"]
    lock = items["package-lock.json"]["eligible_capabilities"]
    # A javascript file is eligible for the javascript capabilities and not for the lockfile ones.
    assert js and "CAP-WK-002-npm-lockfile" not in js
    # A lockfile is eligible for the lockfile capability by name.
    assert "CAP-WK-002-npm-lockfile" in lock and "CAP-WK-001-express-session" not in lock
    # A README is eligible for the generic secret checks, because a key or a password-bearing connection string gets
    # committed into markdown as readily as into a source file. This is a widening of what the coverage view claims and
    # it is asserted rather than assumed: with the shipped registry there is no longer any file that no capability
    # applies to.
    assert items["README.md"]["eligible_capabilities"] == ["CAP-WK-025-aws-access-token",
                                                          "CAP-WK-025-generic-api-key",
                                                          "CAP-WK-035-gcp-api-key",
                                                          "CAP-WK-036-github-fine-grained-pat",
                                                          "CAP-WK-036-github-pat",
                                                          "CAP-WK-036-gitlab-pat",
                                                          "CAP-WK-037-private-key",
                                                          "CAP-WK-038-connection-uri-password"]
    # The other half of the same rule still holds: where a capability set does leave a file uncovered, the answer is an
    # empty list rather than a guess. Narrowing the table here keeps that case tested instead of letting a README stand
    # in for a file nothing covers.
    monkeypatch.setattr(inventory_service, "_capabilities",
                        lambda: {"CAP-WK-001-express-session": {"languages": ["javascript"], "applicability": {}}})
    narrowed = {i["path"]: i for i in inventory(cl, pid, version).json()["items"]}
    assert narrowed["README.md"]["eligible_capabilities"] == []
    assert narrowed["src/server.js"]["eligible_capabilities"] == ["CAP-WK-001-express-session"]
