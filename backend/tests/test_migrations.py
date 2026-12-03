"""TEST-014 (migration part) and Blueprint 03 'Data integrity verification'."""

from __future__ import annotations

import uuid

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from conftest import alembic_config
from helpers import make_world  # noqa: F401  (fixture helpers live next to the tests)
from tracex.infrastructure.database import schema


def test_upgrade_on_empty_database_creates_every_table(migrated_url: str) -> None:
    insp = inspect(create_engine(migrated_url))
    assert set(insp.get_table_names()) - {"alembic_version"} == set(schema.metadata.tables)


def test_models_match_migrations(migrated_url: str) -> None:
    """schema.py (the design) and the frozen migrations must not drift."""
    eng = create_engine(migrated_url)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), schema.metadata)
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


def test_downgrade_to_base_and_back(fresh_db_url: str) -> None:
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    insp = inspect(create_engine(fresh_db_url))
    assert set(insp.get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")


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
        "INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref) "
        "VALUES (:p,:r,1,:d,'k')"
    )
    args = {"p": w["project_id"], "r": w["run_id"], "d": "a" * 64}
    with engine.begin() as conn:
        conn.execute(ins, args)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(ins, args)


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
