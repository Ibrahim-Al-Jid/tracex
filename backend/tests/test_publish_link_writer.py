"""The publish stage writes a stored link the run could not confirm, once, and as its own kind of row (ADR-057, H-2).

A link is the owner's declaration that one artifact version describes another. When it is stored and could not be
confirmed, the run that read it says so in coverage: one row per ordered pair, carrying the reason its state maps to,
excluded from the check counts, and still present in the report body. The row is written by its own statement, so a
re-verification inside the same run replaces the verdict the earlier read wrote, while a check recorded twice in one run
still raises: a duplicate check row is a defect in the pipeline, not a verdict.

These tests drive the stage's own functions - the read, the mapping, the split of the rows and the two writes - against a
migrated database. They do not run a whole review: what a link does to a publication is the subject, and the rest of the
stage has its own tests.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from helpers import make_world
from tracex.engine.stages import publish
from tracex.modules.reviews import coverage, projection

NOW = datetime(2026, 12, 23, 20, 0, tzinfo=UTC)

CHECK = {"check_id": "CAP-WK-001", "state": "executed", "reason": None, "eligible_count": 4, "reviewed_count": 4}

#: The statement the stage's check loop runs, copied here to show what it does with a second write of one check. The
#: loop itself is what the stage keeps; this copy exists so the test can ask the database the same question the loop
#: asks it, without publishing a whole run.
CHECK_WRITE = text(
    "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state,reason,eligible_count,"
    "reviewed_count,config_path) VALUES (:p,:r,:s,:k,:t,:st,:re,:e,:rv,:cp)")


@pytest.fixture()
def world(engine: Engine) -> dict[str, Any]:
    """A project, a run, a scope and the source version the scope pins."""
    return make_world(engine, with_artifact_version=True)


def _declared_version(engine: Engine, world: dict[str, Any], *, role: str = "declared", in_scope: bool = True) -> str:
    """A second artifact version in the same project, recorded in the run's scope under its own role."""
    with engine.begin() as c:
        artifact = c.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'openapi','contract') RETURNING id"),
            {"p": world["project_id"], "a": world["asset_id"]}).scalar_one()
        version = c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,'k2','v1',:d,10) RETURNING id"),
            {"p": world["project_id"], "a": artifact, "d": "c" * 64}).scalar_one()
        if in_scope:
            c.execute(
                text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                     "VALUES (:p,:r,:s,:v,:role)"),
                {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "v": version, "role": role})
    return version


def _link(engine: Engine, world: dict[str, Any], left: str, right: str, *, state: str = "unverified",
          reason: str = "no verification has been run for this pair") -> None:
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO artifact_links(project_id,left_artifact_version_id,right_artifact_version_id,left_digest,"
                 "right_digest,state,relation,reason) VALUES (:p,:l,:r,:ld,:rd,:st,'references',:re)"),
            {"p": world["project_id"], "l": left, "r": right, "ld": "b" * 64, "rd": "c" * 64, "st": state, "re": reason})


def _set_link_state(engine: Engine, world: dict[str, Any], left: str, right: str, *, state: str,
                    reason: str) -> None:
    with engine.begin() as c:
        c.execute(
            text("UPDATE artifact_links SET state=:st, reason=:re WHERE project_id=:p AND left_artifact_version_id=:l "
                 "AND right_artifact_version_id=:r"),
            {"p": world["project_id"], "l": left, "r": right, "st": state, "re": reason})


def _rows(engine: Engine, world: dict[str, Any]) -> list[dict[str, Any]]:
    """The coverage rows the stage builds for this run: its read, then the records, then the rows."""
    with engine.begin() as c:
        links = publish._unverified_links(c, world["project_id"], world["scope_id"])
    records = coverage.compute_coverage({}, [], set(), unverified_links=links)
    return coverage.coverage_rows({}, [], records)


def _write(engine: Engine, world: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """Both writers, in the order the stage runs them: the check loop, then the links' statement."""
    with engine.begin() as c:
        for row in publish.check_rows(rows):
            c.execute(CHECK_WRITE, {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"],
                                    "k": row["check_id"], "t": row["target"], "st": row["state"], "re": row["reason"],
                                    "e": row["eligible_count"], "rv": row["reviewed_count"],
                                    "cp": row["config_path"]})
        publish._write_link_rows(c, world["project_id"], world["run_id"], world["scope_id"], publish.link_rows(rows))


def _stored(engine: Engine, world: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    with engine.connect() as c:
        return [tuple(row) for row in c.execute(
            text("SELECT check_id, target, state, reason FROM coverage_records WHERE run_id=:r AND scope_id=:s"),
            {"r": world["run_id"], "s": world["scope_id"]}).all()]


def _inputs(records: list[dict[str, Any]]) -> projection.ReportInputs:
    return projection.ReportInputs(
        run_id="run-1", scan_id="scan-1", project_id="proj-1", project_name="demo", asset_id="asset-1",
        asset_name="demo-src", artifact_version_id="av-1", scope_id="scope-1", partial=False, generated_at=NOW,
        snapshot_digest="d" * 64, occurrences=[], counts=publish.check_state_counts(records),
        coverage_records=records, inapplicable=[], exclusions=[], comparison={}, limitations=[], code_index={},
        manifest=None, fallbacks=[], model={"enabled": False},
    )


def test_one_unverified_link_in_scope_is_one_row(engine: Engine, world: dict[str, Any]) -> None:
    """A pair in the scope is one row: written by the link statement, never by the check loop as well."""
    left = str(world["artifact_version_id"])
    right = _declared_version(engine, world)
    _link(engine, world, left, right)

    rows = _rows(engine, world)

    assert publish.check_rows(rows) == []
    assert [row["check_id"] for row in publish.link_rows(rows)] == [f"artifact-link:{left}:{right}"]

    _write(engine, world, rows)

    assert _stored(engine, world) == [
        (f"artifact-link:{left}:{right}", ".", "unverified", "link.declared_unchecked")]


def test_the_link_row_is_in_the_report_and_not_in_the_check_counts(engine: Engine, world: dict[str, Any]) -> None:
    left = str(world["artifact_version_id"])
    right = _declared_version(engine, world)
    _link(engine, world, left, right)

    records = [{"check_id": row["check_id"], "state": row["state"], "reason": row["reason"],
                "eligible_count": row["eligible_count"], "reviewed_count": row["reviewed_count"]}
               for row in _rows(engine, world)]
    body = projection.build_payload(_inputs([CHECK, *records]))

    assert [rec["check_id"] for rec in body["coverage"]["records"]] == [
        "CAP-WK-001", f"artifact-link:{left}:{right}"]
    assert body["coverage"]["counts"] == {"executed": 1}


def test_a_link_with_a_side_outside_the_scope_writes_no_row(engine: Engine, world: dict[str, Any]) -> None:
    """The declaration is about an artifact this run did not analyse, so there is nothing for it to have confirmed."""
    left = str(world["artifact_version_id"])
    outside = _declared_version(engine, world, in_scope=False)
    _link(engine, world, left, outside)

    assert _rows(engine, world) == []


def test_a_mismatched_link_says_its_own_reason(engine: Engine, world: dict[str, Any]) -> None:
    """A link that was checked and did not hold is a different statement from one nobody checked."""
    left = str(world["artifact_version_id"])
    right = _declared_version(engine, world)
    _link(engine, world, left, right, state="mismatch", reason="the two digests disagree")

    _write(engine, world, _rows(engine, world))

    assert _stored(engine, world) == [
        (f"artifact-link:{left}:{right}", ".", "unverified", "link.digest_mismatch")]


def test_an_unmapped_state_raises_instead_of_taking_a_default() -> None:
    """A state the map does not name is a bug: the row must not borrow another state's reason."""
    assert publish.link_reason("unverified") == "link.declared_unchecked"
    assert publish.link_reason("mismatch") == "link.digest_mismatch"
    for state in ("target_superseded", "target_missing", "verified", ""):
        with pytest.raises(ValueError, match="has no coverage reason"):
            publish.link_reason(state)


def test_a_check_written_twice_in_one_run_still_raises(engine: Engine, world: dict[str, Any]) -> None:
    """The check loop is unchanged: one run records a check once, and a second write is a defect, not a verdict."""
    row = {**CHECK, "target": ".", "config_path": None}
    _write(engine, world, [row])
    with pytest.raises(IntegrityError, match="uq_coverage_records_run_id_scope_id_check_id_target"):
        _write(engine, world, [row])


def test_a_link_verified_again_in_the_same_run_keeps_one_row(engine: Engine, world: dict[str, Any]) -> None:
    """The later verdict replaces the earlier one on the row the first read wrote, instead of colliding with it."""
    left = str(world["artifact_version_id"])
    right = _declared_version(engine, world)
    _link(engine, world, left, right)

    _write(engine, world, _rows(engine, world))
    _set_link_state(engine, world, left, right, state="mismatch", reason="the two digests disagree")
    _write(engine, world, _rows(engine, world))

    assert _stored(engine, world) == [
        (f"artifact-link:{left}:{right}", ".", "unverified", "link.digest_mismatch")]
