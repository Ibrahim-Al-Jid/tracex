"""A policy or a contract the owner declared reaches the report, because the scope records it when the review is made.

The ``declared`` section is read from ``scope_artifacts`` at publish, and nothing wrote a row there but the source
version, so a stored policy could never appear in a report. TRX-10 asks for the policy to be linked to the source it
applies to; the link is the scope's own row, written with the review, before a worker can claim it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.helpers import make_world
from tests.test_api_flow import NOW, env, setup_project, zip_bytes  # noqa: F401  (the shared PostgreSQL-backed fixture)

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.deterministic.dispatch.runner import ToolResult
from tracex.engine.stages import static as static_stage
from tracex.engine.stages.publish import _declared_inputs
from tracex.modules.reviews import runs, service
from tracex.modules.reviews.projection import DECLARED_DIGEST_MISMATCH_NOTE, declared_section
from tracex.worker.main import run_once

POLICY_LABEL = "security-policy.md"
POLICY_DIGEST = "a" * 64


class _Limiter:
    """The scan rate limiter, which these tests are not about."""

    def check(self, action: str, key: str) -> None:
        return None


def _settings() -> Settings:
    return Settings(session_secret=SecretStr("s" * 40), analyzer_tool_root=TOOL_ROOT)


def _quiet_tool(*_args: object, **_kwargs: object) -> ToolResult:
    """An analyzer that read the tree and found nothing, so a published report needs no installed tool."""
    return ToolResult("semgrep", "0.0.0-test", "ok", 1, 1, 0, scanned_paths=["app.py"])


def _create(engine: Any, world: dict[str, Any]) -> Any:
    """One scan of the world's asset, created the way the route creates it: through the service, in a transaction."""
    # One active review per account: the world's own run is closed so this request is the only one open.
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": world["run_id"]})
    with engine.begin() as c:
        return service.create(c, account_id=world["account_id"], project_id=world["project_id"],
                              asset_id=world["asset_id"], limits=load_limits(), limiter=_Limiter(),
                              digest="d", key=uuid.uuid4().hex)


def _policy_asset(c: Any, project_id: Any) -> Any:
    """The asset a policy hangs off, which no review scans: it holds a declaration, not code."""
    return c.execute(
        text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'policy','security-policy') RETURNING id"),
        {"p": project_id}).scalar_one()


def _artifact(c: Any, *, project_id: Any, asset_id: Any, kind: str = "policy", label: str = POLICY_LABEL) -> Any:
    """One declared artifact, as the intake that is not built yet will write it."""
    return c.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,:k,:l) RETURNING id"),
        {"p": project_id, "a": asset_id, "k": kind, "l": label}).scalar_one()


def _version(c: Any, *, project_id: Any, artifact_id: Any, object_version: str = "v1", digest: str = POLICY_DIGEST,
             created_at: datetime | None = None) -> Any:
    """One version of a declared artifact. Returns its id."""
    values = {"p": project_id, "a": artifact_id, "o": object_version, "d": digest}
    if created_at is None:
        return c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:o,:o,:d,10) RETURNING id"),
            values).scalar_one()
    return c.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,"
             "created_at) VALUES (:p,:a,:o,:o,:d,10,:t) RETURNING id"),
        {**values, "t": created_at}).scalar_one()


def _declare(c: Any, *, project_id: Any, asset_id: Any, kind: str = "policy", label: str = POLICY_LABEL,
             digest: str = POLICY_DIGEST, created_at: datetime | None = None) -> Any:
    """One declared artifact with one version, which is the ordinary case. Returns the version's id."""
    artifact = _artifact(c, project_id=project_id, asset_id=asset_id, kind=kind, label=label)
    return _version(c, project_id=project_id, artifact_id=artifact, digest=digest, created_at=created_at)


def _scope_of(engine: Any, review: Any) -> tuple[Any, Any]:
    """The run and the scope a review was given, and the source version it was pinned to."""
    with engine.connect() as c:
        row = c.execute(
            text("SELECT rr.id AS run_id, s.id AS scope_id, sa.artifact_version_id AS av_id "
                 "FROM review_runs rr JOIN run_scopes s ON s.run_id=rr.id AND s.project_id=rr.project_id "
                 "JOIN scope_artifacts sa ON sa.scope_id=s.id AND sa.role='source' WHERE rr.review_id=:r"),
            {"r": review}).one()
    return row.run_id, row.scope_id


def _roles(engine: Any, review: Any) -> list[tuple[str, str]]:
    """Every row on the review's scope: the artifact version it names, and the role it carries."""
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT sa.artifact_version_id, sa.role FROM scope_artifacts sa "
                 "JOIN review_runs rr ON rr.id=sa.run_id WHERE rr.review_id=:r ORDER BY sa.role"),
            {"r": review}).all()
    return [(str(row.artifact_version_id), row.role) for row in rows]


def test_a_declared_policy_is_recorded_on_the_scope_and_reaches_the_declared_section(engine) -> None:  # type: ignore[no-untyped-def]
    """The whole point: what the owner declared is in the review that was asked for, as data, with its kind."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        version = _declare(c, project_id=world["project_id"], asset_id=_policy_asset(c, world["project_id"]))
    review = _create(engine, world)
    run_id, scope = _scope_of(engine, review)
    with engine.connect() as c:
        items, source_created = _declared_inputs(c, world["project_id"], world["asset_id"], scope,
                                                 world["artifact_version_id"])
    rows = declared_section(items, source_created)["items"]
    assert [(row["kind"], row["label"], row["digest"]) for row in rows] == [("policy", POLICY_LABEL, POLICY_DIGEST)]
    assert rows[0]["artifact_version_id"] == str(version)
    assert ("declared", str(version)) in [(role, av) for av, role in _roles(engine, review)]


def test_a_scope_with_nothing_declared_carries_an_empty_section(engine) -> None:  # type: ignore[no-untyped-def]
    """No declaration is a report with an empty section, not a missing one, and not a row that says nothing."""
    world = make_world(engine, with_artifact_version=True)
    review = _create(engine, world)
    _run_id, scope = _scope_of(engine, review)
    with engine.connect() as c:
        items, source_created = _declared_inputs(c, world["project_id"], world["asset_id"], scope,
                                                 world["artifact_version_id"])
    section = declared_section(items, source_created)
    assert section["items"] == [] and section["stale"] is False
    assert [role for _av, role in _roles(engine, review)] == ["source"]


def test_the_pin_is_still_the_one_source_row(engine) -> None:  # type: ignore[no-untyped-def]
    """A declaration on the scope must not move what the review reads: the pin stays one row, the source version."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        _declare(c, project_id=world["project_id"], asset_id=_policy_asset(c, world["project_id"]))
    review = _create(engine, world)
    run_id, _scope = _scope_of(engine, review)
    with engine.begin() as c:
        scope = runs.pinned_scope(c, run_id)
    assert str(scope.av_id) == str(world["artifact_version_id"])
    assert sorted(role for _av, role in _roles(engine, review)) == ["declared", "source"]


def test_another_projects_declaration_is_not_attached(engine) -> None:  # type: ignore[no-untyped-def]
    """A policy belongs to the project that declared it: one project's review never carries another's declaration."""
    world = make_world(engine, with_artifact_version=True)
    other = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        theirs = _declare(c, project_id=other["project_id"], asset_id=_policy_asset(c, other["project_id"]),
                          label="their-policy.md", digest="f" * 64)
    review = _create(engine, world)
    assert [av for av, _role in _roles(engine, review)] == [str(world["artifact_version_id"])]
    assert str(theirs) not in [av for av, _role in _roles(engine, review)]


def test_the_newest_version_of_one_declaration_is_the_one_recorded(engine) -> None:  # type: ignore[no-untyped-def]
    """Two versions of one policy are one declaration at the version the review was asked for."""
    world = make_world(engine, with_artifact_version=True)
    older = datetime(2026, 1, 1, tzinfo=UTC)
    with engine.begin() as c:
        asset = _policy_asset(c, world["project_id"])
        artifact = _artifact(c, project_id=world["project_id"], asset_id=asset)
        first = _version(c, project_id=world["project_id"], artifact_id=artifact, object_version="v1",
                         digest="b" * 64, created_at=older)
        newest = _version(c, project_id=world["project_id"], artifact_id=artifact, object_version="v2",
                          digest="c" * 64)
    review = _create(engine, world)
    declared_rows = [av for av, role in _roles(engine, review) if role == "declared"]
    assert declared_rows == [str(newest)] and str(first) not in declared_rows


def test_a_declaration_uploaded_after_the_request_is_not_in_that_review(engine) -> None:  # type: ignore[no-untyped-def]
    """The same promise the pin makes: what the review was created with, not what happens to be uploaded later."""
    world = make_world(engine, with_artifact_version=True)
    review = _create(engine, world)
    with engine.begin() as c:
        _declare(c, project_id=world["project_id"], asset_id=_policy_asset(c, world["project_id"]))
    assert [role for _av, role in _roles(engine, review)] == ["source"]


def _declare_stored(c: Any, *, project_id: Any, asset_id: Any, store: Any, body: bytes, label: str = POLICY_LABEL,
                    digest: str | None = None) -> Any:
    """A policy whose bytes are really in the object store, as the intake that is not built yet will write it.

    ``digest`` overrides the one the store computed, which is how a row that names a file other than the one stored is
    written: the store keeps its own bytes, and only the row disagrees with them.
    """
    stored = store.put(f"projects/{project_id}/artifacts/{label}", body)
    artifact = _artifact(c, project_id=project_id, asset_id=asset_id, label=label)
    return c.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
             "VALUES (:p,:a,:k,:v,:d,:n) RETURNING id"),
        {"p": project_id, "a": artifact, "k": stored.key, "v": stored.version,
         "d": digest or stored.digest, "n": stored.size}).scalar_one()


def _published_policy(env, monkeypatch, *, body: bytes, digest: str | None, key: str) -> dict[str, Any]:  # noqa: F811
    """Run one scan of a project that declared ``body`` as its policy, and return the report's declared item."""
    eng, store, login = env
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    client, headers = login(key)
    pid, aid, _intent, _final = setup_project(client, headers, zip_bytes({"app.py": b"x = 1\n"}))
    with eng.begin() as c:
        _declare_stored(c, project_id=pid, asset_id=_policy_asset(c, pid), store=store, body=body, digest=digest)
    created = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                          headers={**headers, "Idempotency-Key": f"{key}-0001"})
    assert created.status_code == 202, created.text
    run_once(eng, _settings(), load_limits(), store, "w1", lambda: NOW)
    report = client.get(f"/v1/projects/{pid}/scans/{created.json()['scan_id']}/report")
    assert report.status_code == 200, report.text
    items = report.json()["declared"]["items"]
    assert len(items) == 1, items
    return items[0]


def test_a_policy_whose_bytes_match_its_digest_is_current_and_carries_its_size(env, monkeypatch) -> None:  # noqa: F811
    """Reading the bytes is the point: the file the row names is the file the store holds, and the body says its size."""
    body = b"# security policy\nno secrets in the tree\n"
    item = _published_policy(env, monkeypatch, body=body, digest=None, key="declared-verified")
    assert item["size_bytes"] == len(body)
    assert item["stale"] is False and item["stale_note"] is None


def test_a_policy_whose_bytes_do_not_match_its_digest_is_reported_stale_and_the_run_still_publishes(env, monkeypatch) -> None:  # noqa: F811
    """A file replaced under its row is named, never silently accepted, and never fatal: the review still publishes."""
    body = b"the bytes that are in the store\n"
    item = _published_policy(env, monkeypatch, body=body, digest="f" * 64, key="declared-mismatch")
    assert item["stale"] is True
    assert item["stale_note"] == DECLARED_DIGEST_MISMATCH_NOTE
    assert item["size_bytes"] == len(body)


def test_a_published_report_carries_the_declared_policy(env, monkeypatch) -> None:  # noqa: F811
    """The section a reader sees: the stored body names the policy, its kind and its digest, with no execution."""
    eng, store, login = env
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    client, headers = login("a")
    pid, aid, _intent, _final = setup_project(client, headers, zip_bytes({"app.py": b"x = 1\n"}))
    with eng.begin() as c:
        _declare(c, project_id=pid, asset_id=_policy_asset(c, pid), digest="e" * 64)
    created = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                          headers={**headers, "Idempotency-Key": "declared-policy-0001"})
    assert created.status_code == 202, created.text
    run_once(eng, _settings(), load_limits(), store, "w1", lambda: NOW)
    report = client.get(f"/v1/projects/{pid}/scans/{created.json()['scan_id']}/report")
    assert report.status_code == 200, report.text
    assert [(item["kind"], item["label"], item["digest"]) for item in report.json()["declared"]["items"]] == [
        ("policy", POLICY_LABEL, "e" * 64)]
