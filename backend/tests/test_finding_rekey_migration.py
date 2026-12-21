"""A stored finding is re-keyed onto the identity that does not carry a line, and keeps what hangs off it (ERR-17).

The migration is the half of ERR-17 that a unit test cannot reach: the new fingerprint is computed by the code that will
use it, and the rows that carry a person's decision - the disposition and the priority override - move with the finding
rather than staying on a row nobody will match again.

No real data is migrated by this: the test builds a database at the revision before the migration, writes one finding the
old code would have written, and runs the migration over it.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world

from tracex.modules.findings.identity import cluster_observations

OLD = "fp2|WK-001|app.js|dep:app.js|gitleaks.aws-access-token|20|0"


#: Every table this migration can touch, each with its own statement rather than a name spliced into one.
DUMP = {
    "findings": text("SELECT * FROM findings ORDER BY id"),
    "finding_occurrences": text("SELECT * FROM finding_occurrences ORDER BY id"),
    "finding_dispositions": text("SELECT * FROM finding_dispositions ORDER BY id"),
    "finding_overrides": text("SELECT * FROM finding_overrides ORDER BY id"),
    "finding_evidence": text("SELECT * FROM finding_evidence ORDER BY id"),
    "risk_assessments": text("SELECT * FROM risk_assessments ORDER BY id"),
    "evidence": text("SELECT * FROM evidence ORDER BY id"),
    "observations": text("SELECT * FROM observations ORDER BY id"),
}


def _dump(engine) -> dict[str, list[tuple]]:  # type: ignore[no-untyped-def]
    """Every row of every table this migration can touch, so "nothing changed" is compared and not assumed."""
    with engine.begin() as c:
        return {name: [tuple(row) for row in c.execute(statement).all()] for name, statement in DUMP.items()}


def _old_fingerprint(weakness: str, path: str, identity: str) -> str:
    """A key the old code could have written for this observation: the identity is in it, so two differ."""
    return hashlib.sha256(f"fp2|{weakness}|{path}|dep:{identity}|0".encode()).hexdigest()


def _seed(url: str) -> dict[str, object]:
    """One finding the old code would have written: a secret at line 20, with a disposition and an override on it."""
    engine = create_engine(url, future=True)
    world = make_world(engine, with_artifact_version=True)
    locator = {"path": "app.js", "start_line": 20, "end_line": 20}
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
            "VALUES (:p,:r,:s,NULL,'secret_match','gitleaks.aws-access-token',CAST(:loc AS jsonb),CAST(:pl AS jsonb))"),
            {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "loc": json.dumps(locator),
             "pl": json.dumps({"weakness_id": "WK-001", "identity": "app.js"})})
        evidence = c.execute(text(
            "INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,provenance,"
            "source_kind) VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,'{}'::jsonb,'code') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "a": world["artifact_version_id"],
             "loc": json.dumps(locator), "d": "a" * 64}).scalar_one()
        old = _old_fingerprint("WK-001", "app.js", "app.js")
        finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                 "VALUES (:p,2,:f,'WK-001') RETURNING id"),
                            {"p": world["project_id"], "f": old}).scalar_one()
        occurrence = c.execute(text(
            "INSERT INTO finding_occurrences(project_id,run_id,scope_id,finding_id,validation_state) "
            "VALUES (:p,:r,:s,:f,'validated') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "f": finding}).scalar_one()
        c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                       "VALUES (:p,:r,:o,:e,'primary')"),
                  {"p": world["project_id"], "r": world["run_id"], "o": occurrence, "e": evidence})
        c.execute(text("INSERT INTO finding_dispositions(project_id,finding_id,state,reason,cause) "
                       "VALUES (:p,:f,'accepted_risk','known and accepted','owner')"),
                  {"p": world["project_id"], "f": finding})
        c.execute(text("INSERT INTO finding_overrides(project_id,finding_id,priority,reason,actor_id) "
                       "VALUES (:p,:f,'P2','the owner lowered it',:a)"),
                  {"p": world["project_id"], "f": finding, "a": world["account_id"]})
    engine.dispose()
    return {"world": world, "old": old, "finding": finding}


def test_the_migration_rekeys_the_finding_and_carries_its_decisions(fresh_db_url: str) -> None:
    command.upgrade(alembic_config(fresh_db_url), "0043")
    seeded = _seed(fresh_db_url)
    world, old = seeded["world"], seeded["old"]
    command.upgrade(alembic_config(fresh_db_url), "head")

    expected = cluster_observations([{
        "weakness_id": "WK-001", "rule_id": "gitleaks.aws-access-token",
        "locator": {"path": "app.js", "start_line": 20, "end_line": 20},
        "payload": {"weakness_id": "WK-001", "identity": "app.js"}, "identity": "app.js"}], None)[0].fingerprint

    engine = create_engine(fresh_db_url, future=True)
    try:
        with engine.begin() as c:
            row = c.execute(text("SELECT id, fingerprint, fingerprint_version FROM findings "
                                 "WHERE project_id=:p"), {"p": world["project_id"]}).one()
            assert (row.fingerprint, row.fingerprint_version) == (expected, 3), row
            assert row.fingerprint != old, "the row kept the key that carries the line"
            states = [r.state for r in c.execute(text("SELECT state FROM finding_dispositions WHERE finding_id=:f"),
                                                 {"f": row.id}).all()]
            priorities = [r.priority for r in c.execute(text("SELECT priority FROM finding_overrides WHERE finding_id=:f"),
                                                        {"f": row.id}).all()]
            assert states == ["accepted_risk"], "the disposition stayed behind on the old key"
            assert priorities == ["P2"], "the priority override stayed behind on the old key"
            mapping = c.execute(text("SELECT old_fingerprint, new_fingerprint FROM finding_rekey_0044 "
                                     "WHERE finding_id=:f"), {"f": row.id}).one()
            assert (mapping.old_fingerprint, mapping.new_fingerprint) == (old, expected)
        # Reversible: the old key comes back with the version it belonged to.
        command.downgrade(alembic_config(fresh_db_url), "0043")
        with engine.begin() as c:
            back = c.execute(text("SELECT fingerprint, fingerprint_version FROM findings WHERE id=:f"),
                             {"f": row.id}).one()
        assert (back.fingerprint, back.fingerprint_version) == (old, 2), back
    finally:
        engine.dispose()


def test_a_finding_whose_evidence_matches_no_cluster_keeps_its_own_key(fresh_db_url: str) -> None:
    """No guess: a row the migration cannot place is left with its own identity and recorded with a null new key."""
    command.upgrade(alembic_config(fresh_db_url), "0043")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    with engine.begin() as c:
        old = _old_fingerprint("WK-001", "app.js", "app.js")
        c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                       "VALUES (:p,2,:f,'WK-001')"), {"p": world["project_id"], "f": old})
    engine.dispose()
    command.upgrade(alembic_config(fresh_db_url), "head")
    engine = create_engine(fresh_db_url, future=True)
    try:
        with engine.begin() as c:
            row = c.execute(text("SELECT fingerprint, fingerprint_version FROM findings WHERE project_id=:p"),
                            {"p": world["project_id"]}).one()
            mapping = c.execute(text("SELECT new_fingerprint FROM finding_rekey_0044 WHERE project_id=:p"),
                                {"p": world["project_id"]}).one()
        assert (row.fingerprint, row.fingerprint_version) == (old, 3)
        assert mapping.new_fingerprint is None
    finally:
        engine.dispose()


def _seed_collision(url: str) -> dict[str, object]:
    """Two findings whose own evidence points at one cluster: both propose the same new key."""
    engine = create_engine(url, future=True)
    world = make_world(engine, with_artifact_version=True)
    locator = {"path": "app.js", "start_line": 20, "end_line": 20}
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
            "VALUES (:p,:r,:s,NULL,'secret_match','gitleaks.aws-access-token',CAST(:loc AS jsonb),CAST(:pl AS jsonb))"),
            {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "loc": json.dumps(locator),
             "pl": json.dumps({"weakness_id": "WK-001", "identity": "app.js"})})
        for old in (_old_fingerprint("WK-001", "app.js", "app.js"), _old_fingerprint("WK-001", "app.js", "second")):
            finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                     "VALUES (:p,2,:f,'WK-001') RETURNING id"),
                                {"p": world["project_id"], "f": old}).scalar_one()
            evidence = c.execute(text(
                "INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,provenance,"
                "source_kind) VALUES (:p,:r,:s,:a,CAST(:loc AS jsonb),:d,'{}'::jsonb,'code') RETURNING id"),
                {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"],
                 "a": world["artifact_version_id"], "loc": json.dumps(locator), "d": "a" * 64}).scalar_one()
            occurrence = c.execute(text(
                "INSERT INTO finding_occurrences(project_id,run_id,scope_id,finding_id,validation_state) "
                "VALUES (:p,:r,:s,:f,'validated') RETURNING id"),
                {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "f": finding}).scalar_one()
            c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                           "VALUES (:p,:r,:o,:e,'primary')"),
                      {"p": world["project_id"], "r": world["run_id"], "o": occurrence, "e": evidence})
    engine.dispose()
    return world


def test_a_collision_stops_the_migration_and_leaves_every_row_as_it_was(fresh_db_url: str) -> None:
    """Two findings proposing one key is a decision for a person, so the migration refuses instead of picking one."""
    command.upgrade(alembic_config(fresh_db_url), "0043")
    _seed_collision(fresh_db_url)
    engine = create_engine(fresh_db_url, future=True)
    try:
        before = _dump(engine)
        assert len(before["findings"]) == 2
        with pytest.raises(RuntimeError) as raised:
            command.upgrade(alembic_config(fresh_db_url), "head")
        message = str(raised.value)
        assert "finding re-key collision" in message and "key" in message and "rows" in message
        assert "app.js" not in message, "the abort message carried a path into the deployment log"
        assert _dump(engine) == before, "the migration changed a row before it refused"
        with engine.begin() as c:
            assert c.execute(text("SELECT to_regclass('finding_rekey_0044')")).scalar() is None, \
                "the side table was created before the collision was checked"
    finally:
        engine.dispose()


def test_a_finding_that_is_gone_leaves_its_rekey_row_and_the_downgrade_does_not_raise_it(fresh_db_url: str) -> None:
    """The re-key row is a record of what the migration did, not a child of the finding (ERR-17, decided in #356).

    No path deletes a single finding today: the only delete is the project purge, and that removes the mapping rows with
    the project because it removes every project-scoped table in its own order. This pins the rule for the path that will
    exist, and the two halves of it:

    * deleting a finding does not delete its row, because the row can only restore that finding's key and the finding is
      already gone - so nothing is preserved by deleting it, and the record of the re-key (and of any collision it
      recorded) is;
    * a downgrade over a row whose finding is gone updates nothing, raises nothing, and never re-creates the finding.
    """
    command.upgrade(alembic_config(fresh_db_url), "0043")
    seeded = _seed(fresh_db_url)
    finding = seeded["finding"]
    command.upgrade(alembic_config(fresh_db_url), "0044")

    engine = create_engine(fresh_db_url, future=True)
    try:
        with engine.begin() as c:
            recorded = c.execute(text("SELECT old_fingerprint, new_fingerprint FROM finding_rekey_0044 "
                                      "WHERE finding_id=:f"), {"f": finding}).one()
            # The immutable tables reject a delete unless the transaction names the project it is purging - the same
            # setting the purge uses (migration 0005, ADR-027). Nothing else in the tree deletes a finding.
            c.execute(text("SELECT set_config('tracex.purge_project', :p, true)"), {"p": str(seeded["world"]["project_id"])})
            # The finding's children first, in the order their RESTRICT foreign keys demand, the way the purge does it.
            for statement in (
                "DELETE FROM finding_evidence WHERE occurrence_id IN "
                "(SELECT id FROM finding_occurrences WHERE finding_id=:f)",
                "DELETE FROM risk_assessments WHERE occurrence_id IN "
                "(SELECT id FROM finding_occurrences WHERE finding_id=:f)",
                "DELETE FROM finding_occurrences WHERE finding_id=:f",
                "DELETE FROM finding_dispositions WHERE finding_id=:f",
                "DELETE FROM finding_overrides WHERE finding_id=:f",
                "DELETE FROM findings WHERE id=:f",
            ):
                c.execute(text(statement), {"f": finding})
            left = c.execute(text("SELECT old_fingerprint, new_fingerprint FROM finding_rekey_0044 "
                                  "WHERE finding_id=:f"), {"f": finding}).one_or_none()
        assert left is not None, "deleting the finding deleted the record of what the migration did to it"
        assert (left.old_fingerprint, left.new_fingerprint) == (recorded.old_fingerprint, recorded.new_fingerprint)

        command.downgrade(alembic_config(fresh_db_url), "0043")
        with engine.begin() as c:
            assert c.execute(text("SELECT id FROM findings WHERE id=:f"), {"f": finding}).one_or_none() is None, (
                "the downgrade raised a finding that had been deleted")
            assert c.execute(text("SELECT to_regclass('finding_rekey_0044')")).scalar() is None
    finally:
        engine.dispose()
