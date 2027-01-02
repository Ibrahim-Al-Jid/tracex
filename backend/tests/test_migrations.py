"""TEST-014 (migration part) and Blueprint 03 'Data integrity verification'."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError

from conftest import alembic_config
from helpers import make_world  # noqa: F401  (fixture helpers live next to the tests)
from tracex.infrastructure.database import schema
from tracex.infrastructure.render import pdf as report_pdf

# Migration 0023 partitions audit_events and security_events by month. The monthly children are created by the
# migration and the maintenance pass and are not tables schema.py declares: the parent is the declared table.
_PARTITION_CHILD = re.compile(r"^(audit|security)_events_\d{4}_\d{2}$")


def _not_a_partition_child(obj, name, type_, reflected, compare_to) -> bool:  # type: ignore[no-untyped-def]
    table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
    return not (table and _PARTITION_CHILD.match(table))


def test_upgrade_on_empty_database_creates_every_table(migrated_url: str) -> None:
    insp = inspect(create_engine(migrated_url))
    tables = {t for t in insp.get_table_names() if not _PARTITION_CHILD.match(t)}
    assert tables - {"alembic_version"} == set(schema.metadata.tables)


def test_models_match_migrations(migrated_url: str) -> None:
    """schema.py (the design) and the frozen migrations must not drift."""
    eng = create_engine(migrated_url)
    with eng.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True, "include_object": _not_a_partition_child}),
            schema.metadata)
    assert diff == []


def test_upgrade_from_previous_revision_keeps_data_and_enables_triggers(fresh_db_url: str) -> None:
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0001")
    eng = create_engine(fresh_db_url, future=True)
    with eng.begin() as conn:
        acc = conn.execute(text("INSERT INTO accounts(issuer,subject) VALUES ('i','s') RETURNING id")).scalar_one()
        conn.execute(text("INSERT INTO audit_events(event_type,request_id,outcome) VALUES ('x','r','allowed')"))
        conn.execute(text("UPDATE audit_events SET outcome='denied'"))  # allowed before 0002
    command.upgrade(cfg, "head")
    with eng.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_events")).scalar_one() == 1
        assert conn.execute(text("SELECT id FROM accounts")).scalar_one() == acc
    with pytest.raises(DBAPIError), eng.begin() as conn:
        conn.execute(text("UPDATE audit_events SET outcome='allowed'"))
    with pytest.raises(DBAPIError), eng.begin() as conn:
        conn.execute(text("DELETE FROM audit_events"))


def test_upgrade_from_0024_on_a_populated_database_backfills_ordinals_and_downgrades(fresh_db_url: str) -> None:
    """The populated path, which an empty database never exercises: 0025 backfills ``reports`` while the table's
    immutability trigger (0002) is lifted for those writes, so an instance that has already published reports upgrades
    instead of aborting. Two of the three reports are on the same day and take ordinals 1 and 2 in publish order; the
    third is alone on its day and takes 1. The guard is back on afterwards, and the downgrade also runs populated.
    """
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0024")
    eng = create_engine(fresh_db_url, future=True)
    w = make_world(eng)
    with eng.begin() as conn:
        for attempt, generated_at in enumerate(
                ["2026-12-06T00:00:00+00:00", "2026-12-06T09:00:00+00:00", "2026-12-07T00:00:00+00:00"], start=2):
            run_id = conn.execute(
                text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,:a) RETURNING id"),
                {"p": w["project_id"], "r": w["review_id"], "a": attempt},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,created_at) "
                     "VALUES (:p,:r,2,:d,:ref,:ts)"),
                {"p": w["project_id"], "r": run_id, "d": "a" * 64,
                 "ref": f'inline:{{"generated_at":"{generated_at}"}}', "ts": generated_at},
            )
    command.upgrade(cfg, "0025")  # this is the assertion that the populated upgrade completes
    with eng.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0025"
        numbered = conn.execute(
            text("SELECT report_date, ordinal FROM reports ORDER BY report_date, ordinal")).all()
    assert [(str(d), o) for d, o in numbered] == [("2026-12-06", 1), ("2026-12-06", 2), ("2026-12-07", 1)]
    with pytest.raises(DBAPIError), eng.begin() as conn:  # the guard is back on for every other write
        conn.execute(text("UPDATE reports SET ordinal = 9"))
    command.downgrade(cfg, "0024")  # the downgrade also runs populated
    assert "ordinal" not in {c["name"] for c in inspect(eng).get_columns("reports")}
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM reports")).scalar_one() == 3


def test_backfilled_report_date_is_the_day_the_downloaded_name_uses(fresh_db_url: str) -> None:
    """One source of truth for a report's day: the backfill reads the same field the file name is built from.

    A pre-0025 body records when it was generated, and ``report_pdf.file_name`` takes its day from that field, so a row
    whose ``created_at`` falls on another day must still be dated by its body, or the saved file and the column would
    disagree. The second row's body carries no ``generated_at``: that is the fallback branch, where the column takes
    ``created_at`` and the name carries no day at all ("undated"), so there is nothing for the two to disagree about.
    """
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0024")
    eng = create_engine(fresh_db_url, future=True)
    w = make_world(eng)
    bodies = {
        # (created_at, body): the body's day is five days before the row was created
        "from_body": ("2026-12-06T00:00:00+00:00", '{"generated_at":"2026-12-01T10:00:00+00:00","project":{"name":"p"}}'),
        # no generated_at in the body at all
        "fallback": ("2026-12-05T00:00:00+00:00", '{"project":{"name":"p"}}'),
    }
    with eng.begin() as conn:
        for attempt, (label, (created_at, body)) in enumerate(bodies.items(), start=2):
            run_id = conn.execute(
                text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,:a) RETURNING id"),
                {"p": w["project_id"], "r": w["review_id"], "a": attempt},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,created_at) "
                     "VALUES (:p,:r,2,:d,:ref,:ts)"),
                {"p": w["project_id"], "r": run_id, "d": "a" * 64, "ref": "inline:" + body, "ts": created_at},
            )
            bodies[label] = (created_at, body, run_id)
    command.upgrade(cfg, "0025")
    with eng.connect() as conn:
        rows = {label: (conn.execute(
            text("SELECT report_date, ordinal, payload_ref FROM reports WHERE run_id=:r"), {"r": run_id}).one(), body)
            for label, (_created_at, body, run_id) in bodies.items()}
    from_body, from_body_body = rows["from_body"]
    fallback, fallback_body = rows["fallback"]
    # the row whose body says 2026-12-01 keeps that day, though it was created on 2026-12-06
    assert str(from_body.report_date) == "2026-12-01"
    assert report_pdf.file_name(json.loads(from_body_body), from_body.ordinal) == "TraceX-p-2026-12-01.pdf"
    assert f"-{from_body.report_date.isoformat()}" in report_pdf.file_name(
        json.loads(from_body_body), from_body.ordinal)
    # the body with no generated_at falls back to created_at, and the name carries no day to disagree with
    assert str(fallback.report_date) == "2026-12-05"
    assert report_pdf.file_name(json.loads(fallback_body), fallback.ordinal) == "TraceX-p-undated.pdf"


def test_backfilled_report_date_is_utc_under_any_session_time_zone(fresh_db_url: str, pg_admin_url: str) -> None:
    """``report_date`` is UTC by definition, so the backfill dates a row the same way on any server.

    The same three bodies are backfilled twice: once with the session time zone set to ``UTC`` and once to
    ``Africa/Cairo``. The 23:30Z body is the one a local cast moves to the next day, so it is the row that proves the
    cast. Both runs must date it 2026-12-05, and the day in the downloaded file name must be the column's day.
    """
    seeded = {
        "2026-12-05T23:30:00+00:00": "2026-12-06T05:00:00+00:00",  # 23:30Z: a local cast makes this the 6th
        "2026-12-06T09:00:00+00:00": "2026-12-06T00:00:00+00:00",
        "2026-12-07T00:00:00+00:00": "2026-12-07T00:00:00+00:00",
    }

    def backfilled(url: str, zone: str) -> dict[str, tuple[str, str]]:
        base = make_url(url)
        cfg = alembic_config(base.set(query={**base.query, "options": f"-c timezone={zone}"})
                             .render_as_string(hide_password=False))
        command.upgrade(cfg, "0024")
        eng = create_engine(url, future=True)
        w = make_world(eng)
        with eng.begin() as conn:
            for attempt, (generated_at, created_at) in enumerate(seeded.items(), start=2):
                run_id = conn.execute(
                    text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,:a) RETURNING id"),
                    {"p": w["project_id"], "r": w["review_id"], "a": attempt},
                ).scalar_one()
                conn.execute(
                    text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,created_at) "
                         "VALUES (:p,:r,2,:d,:ref,:ts)"),
                    {"p": w["project_id"], "r": run_id, "d": "a" * 64,
                     "ref": f'inline:{{"generated_at":"{generated_at}","project":{{"name":"p"}}}}', "ts": created_at},
                )
        command.upgrade(cfg, "0025")
        with eng.connect() as conn:
            rows = conn.execute(text("SELECT report_date, ordinal, payload_ref FROM reports")).all()
        eng.dispose()
        out = {}
        for day, ordinal, ref in rows:
            body = json.loads(ref[len("inline:"):])
            out[body["generated_at"]] = (str(day), report_pdf.file_name(body, ordinal))
        return out

    utc = backfilled(fresh_db_url, "UTC")
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        cairo = backfilled(make_url(pg_admin_url).set(database=name).render_as_string(hide_password=False),
                           "Africa/Cairo")
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()

    assert utc == cairo
    assert utc["2026-12-05T23:30:00+00:00"][0] == "2026-12-05"
    for day, file_name in utc.values():
        assert f"-{day}" in file_name


def test_downgrade_to_base_and_back(fresh_db_url: str) -> None:
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    insp = inspect(create_engine(fresh_db_url))
    assert set(insp.get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")


def test_downgrade_refuses_to_drop_imported_data(engine) -> None:  # type: ignore[no-untyped-def]
    """A source asset is valid at 0045. Its extra observations still have nowhere to go."""
    world = make_world(engine)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO imported_observations(project_id,asset_id,source,captured_at,environment,content,"
            "content_digest,content_digest_serialization,content_bytes,record_count) "
            "VALUES (:p,:a,'integration',now(),'test','[]',:digest,'jcs-rfc8785-v1',2,0)"),
            {"p": world["project_id"], "a": world["asset_id"], "digest": "a" * 64})
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with pytest.raises(DBAPIError, match="0046 rollback would discard"):
        command.downgrade(cfg, "0045")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM imported_observations")).scalar_one() == 1
        assert conn.execute(text("SELECT to_regclass('artifact_links')")).scalar_one()


def test_downgrade_preserves_unfinished_deletions(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pending_object_deletions(project_id,object_ref,kind) VALUES (:p,:ref,'cache')"),
                     {"p": world["project_id"], "ref": f"projects/{world['project_id']}/runs/test@v1"})
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with pytest.raises(DBAPIError, match="Drain pending object deletions"):
        command.downgrade(cfg, "0047")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM pending_object_deletions")).scalar_one() == 1


def test_every_foreign_key_is_indexed(engine) -> None:  # type: ignore[no-untyped-def]
    insp = inspect(engine)
    missing = []
    for table in schema.metadata.tables:
        index_cols = [tuple(ix["column_names"]) for ix in insp.get_indexes(table)]
        index_cols += [tuple(u["column_names"]) for u in insp.get_unique_constraints(table)]
        index_cols.append(tuple(insp.get_pk_constraint(table)["constrained_columns"]))
        for fk in insp.get_foreign_keys(table):
            cols = tuple(fk["constrained_columns"])
            if not any(ic[: len(cols)] == cols for ic in index_cols):
                missing.append((table, cols))
    assert missing == []


def test_composite_fk_rejects_cross_project_references(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    other = make_world(engine)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        # artifact in project A pointing at an asset of project B
        conn.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x')"),
            {"p": w["project_id"], "a": other["asset_id"]},
        )


def test_run_scoped_links_reject_other_run(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine, with_second_run=True)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        # observation in run 2 pointing at a scope of run 1
        conn.execute(
            text(
                "INSERT INTO observations(project_id,run_id,scope_id,kind,rule_id,locator,normalized_payload) "
                "VALUES (:p,:r2,:s1,'k','r','{}','{}')"
            ),
            {"p": w["project_id"], "r2": w["run2_id"], "s1": w["scope_id"]},
        )


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO accounts(email) SELECT email FROM accounts",  # duplicate email
        "UPDATE review_runs SET state='running', ended_at=now()",  # non-terminal with end time
        "UPDATE review_runs SET state='bogus'",
        "UPDATE jobs SET lease_generation=-1",
        "UPDATE jobs SET state='leased'",  # leased requires lease_until
        "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,eligible_count,reviewed_count) "
        "SELECT project_id,run_id,id,'c2','executed',NULL,1,2 FROM run_scopes",
        "INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state) SELECT project_id,run_id,id,'c3','skipped' "
            "FROM run_scopes",
        "UPDATE review_runs SET attempt=0",
        "UPDATE artifact_versions SET digest='x'",  # immutable AND malformed
    ],
)
def test_constraints_reject_invalid_rows(engine, sql: str) -> None:  # type: ignore[no-untyped-def]
    make_world(engine, with_job=True, with_artifact_version=True)
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as conn:
        conn.execute(text(sql))


def test_one_terminal_publication_per_run(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    ins = text(
        "INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
        "VALUES (:p,:r,1,:d,'k',current_date,1)"
    )
    args = {"p": w["project_id"], "r": w["run_id"], "d": "a" * 64}
    with engine.begin() as conn:
        conn.execute(ins, args)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(ins, args)


def test_one_report_per_number_per_project_and_day(engine) -> None:  # type: ignore[no-untyped-def]
    """The number that names a file is frozen at publish, so two reports cannot claim the same one."""
    w = make_world(engine)
    ins = text(
        "INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,report_date,ordinal) "
        "VALUES (:p,:r,1,:d,'k',current_date,:o)"
    )
    with engine.begin() as conn:
        conn.execute(ins, {"p": w["project_id"], "r": w["run_id"], "d": "a" * 64, "o": 1})
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(ins, {"p": w["project_id"], "r": w["run_id"], "d": "a" * 64, "o": 1})


def test_immutable_tables_reject_update_and_delete(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine, with_artifact_version=True)
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE artifact_versions SET size_bytes = size_bytes + 1"))
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("DELETE FROM artifact_versions"))
    assert w["artifact_version_id"] is not None


def test_verification_history_is_append_only(engine) -> None:  # type: ignore[no-untyped-def]
    """The schema and migration 0009 call the history append-only, so the database must enforce it."""
    with engine.begin() as conn:
        account_id = conn.execute(text(
            "INSERT INTO accounts(email,display_name) VALUES ('vh@x.test','n') RETURNING id"
        )).scalar_one()
        connection_id = conn.execute(text(
            "INSERT INTO model_connections(account_id,provider,secret_ref,status) "
            "VALUES (:a,'fake','r','ready') RETURNING id"
        ), {"a": account_id}).scalar_one()
        conn.execute(text(
            "INSERT INTO model_connection_verification_history(model_connection_id,provider,status) "
            "VALUES (:c,'fake','ready')"
        ), {"c": connection_id})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE model_connection_verification_history SET status='invalid'"))
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("DELETE FROM model_connection_verification_history"))


def test_no_cascading_delete(engine) -> None:  # type: ignore[no-untyped-def]
    w = make_world(engine)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("DELETE FROM projects WHERE id=:p"), {"p": w["project_id"]})
    assert isinstance(uuid.UUID(str(w["project_id"])), uuid.UUID)


# ---- R1.5 review defect M7: CHECK constraints of 0014, 0015 and 0016, and their parity with schema.py ----


def _check_names_in_database(engine) -> set[tuple[str, str]]:  # type: ignore[no-untyped-def]
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT c.relname, k.conname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
            "WHERE k.contype = 'c' AND c.relnamespace = 'public'::regnamespace")).all()
    return {(r[0], r[1]) for r in rows}


def test_every_check_constraint_in_schema_exists_in_the_migrated_database_and_back(engine) -> None:  # type: ignore[no-untyped-def]
    """alembic's compare_metadata does not look at CHECK constraints, so this closes that gap by name.

    Every CHECK schema.py declares is in the migrated database under the same name, and the migrated database holds no
    CHECK that schema.py does not declare.
    """
    from sqlalchemy import CheckConstraint  # noqa: PLC0415
    declared = set()
    for table in schema.metadata.tables.values():
        for con in table.constraints:
            if isinstance(con, CheckConstraint) and con.name is not None:
                declared.add((table.name, str(con.name)))
    present = {(t, n) for t, n in _check_names_in_database(engine)
               if n.startswith("ck_") and not _PARTITION_CHILD.match(t)}
    assert declared - present == set(), "declared in schema.py, missing from the migrations"
    assert present - declared == set(), "created by a migration, missing from schema.py"


def _agent_run(conn, agent: str | None, unit: str | None, attempt: int = 1) -> None:  # type: ignore[no-untyped-def]
    conn.execute(text(
        "INSERT INTO stage_runs(project_id,run_id,stage_id) SELECT project_id,id,'specialist_analysis' FROM review_runs LIMIT 1"))
    conn.execute(text(
        "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,agent_id,unit_id,attempt) "
        "SELECT s.project_id,s.run_id,s.id,'v','{}'::jsonb,:a,:u,:t FROM stage_runs s LIMIT 1"),
        {"a": agent, "u": unit, "t": attempt})


@pytest.mark.parametrize(("agent", "unit", "attempt"), [
    ("AGT-1", "d5:AGT-001", 1),      # 0014 agent_id format
    ("agt-001", "d5:AGT-001", 1),
    ("AGT-001", "d5:AGT-001", 0),    # 0015 attempt_positive
    ("AGT-001", None, 1),            # 0016 agent_has_unit
])
def test_agent_runs_constraints_reject_invalid_rows(engine, agent, unit, attempt) -> None:  # type: ignore[no-untyped-def]
    make_world(engine, with_job=True)
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as conn:
        _agent_run(conn, agent, unit, attempt)


def test_agent_runs_accept_a_valid_agent_row_and_a_unit_row_without_an_agent(engine) -> None:  # type: ignore[no-untyped-def]
    make_world(engine, with_job=True)
    with engine.begin() as conn:
        _agent_run(conn, "AGT-001", "d5:AGT-001")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,unit_id,attempt) "
            "SELECT project_id,run_id,id,'v','{}'::jsonb,'d6:unit',1 FROM stage_runs LIMIT 1"))


def test_one_attempt_per_unit_is_unique_and_a_new_attempt_is_allowed(engine) -> None:  # type: ignore[no-untyped-def]
    make_world(engine, with_job=True)
    with engine.begin() as conn:
        _agent_run(conn, "AGT-001", "d5:AGT-001", 1)
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,agent_id,unit_id,attempt) "
            "SELECT project_id,run_id,stage_run_id,'v','{}'::jsonb,agent_id,unit_id,attempt FROM agent_runs"))
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_runs(project_id,run_id,stage_run_id,profile_version,budget,agent_id,unit_id,attempt) "
            "SELECT project_id,run_id,stage_run_id,'v','{}'::jsonb,agent_id,unit_id,2 FROM agent_runs"))


def _insert_account(conn, email: str, username: str | None) -> None:  # type: ignore[no-untyped-def]
    conn.execute(text("INSERT INTO accounts(email,password_hash,username) VALUES (:e,'x',:u)"), {"e": email, "u": username})


def test_0030_the_database_refuses_a_username_the_service_would_refuse(migrated_url: str) -> None:
    eng = create_engine(migrated_url)
    with eng.begin() as conn:
        _insert_account(conn, "none@x.test", None)
        _insert_account(conn, "ok@x.test", "a.b_c-9")
    for bad in ("ab", "Upper", "has space", "-leading", "x" * 33, "line\nbreak"):
        with pytest.raises(IntegrityError), eng.begin() as conn:
            _insert_account(conn, f"{abs(hash(bad))}@x.test", bad)
    eng.dispose()


def test_0030_refuses_to_migrate_over_a_bad_username_and_leaves_it_alone(fresh_db_url: str) -> None:
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0029")
    eng = create_engine(fresh_db_url)
    with eng.begin() as conn:
        _insert_account(conn, "bad@x.test", "Not Valid")
    with pytest.raises(DBAPIError):
        command.upgrade(cfg, "0030")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT username FROM accounts WHERE email='bad@x.test'")).scalar_one() == "Not Valid"
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0029"
    eng.dispose()


def test_0030_downgrade_drops_the_check(fresh_db_url: str) -> None:
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0030")
    command.downgrade(cfg, "0029")
    eng = create_engine(fresh_db_url)
    with eng.begin() as conn:
        _insert_account(conn, "any@x.test", "Anything Goes")
    eng.dispose()


def test_the_generator_refuses_to_replace_the_frozen_baseline() -> None:
    """TX-040: a plain run rewrote 0001, the first migration every database is built from, and nothing failed.

    The guard is what makes the file history rather than a build artefact, so the test runs the real script and checks
    the file it would have replaced. The flag path is deliberately not exercised here: it rewrites a tracked file, and a
    test that has to dirty the source tree to prove a refusal is worth less than the plain run it guards.
    """
    script = Path(__file__).resolve().parents[2] / "scripts" / "generate_initial_migration.py"
    baseline = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_r1_core.py"
    before = baseline.read_text(encoding="utf-8")
    run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "frozen baseline" in run.stderr
    assert "--rewrite-frozen-baseline" in run.stderr
    assert baseline.read_text(encoding="utf-8") == before
