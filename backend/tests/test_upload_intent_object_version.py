"""An upload intent's key and version are two columns, and one key still means one intent (IMP-52).

The version was packed into the key with an "@", so "has the put happened" was a substring search on a path. The pair is
unique with NULLS NOT DISTINCT, because under PostgreSQL's default a unique pair treats every NULL as distinct and an
intent that has not been written to yet would stop colliding with another intent for the same key.
"""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from conftest import alembic_config
from helpers import make_world

DIGEST = "a" * 64


def _intent(conn, world, key: str, version: str | None = None):  # type: ignore[no-untyped-def]
    return conn.execute(
        text("INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,object_version,"
             "expected_digest,expected_size,expires_at) VALUES (:p,:a,:c,'source',:k,:v,:d,10,now()) RETURNING id"),
        {"p": world["project_id"], "a": world["asset_id"], "c": world["account_id"], "k": key, "v": version,
         "d": DIGEST}).scalar_one()


def _intent_before_the_migration(conn, world, key: str):  # type: ignore[no-untyped-def]
    """A row as the table held it at 0039: one packed key and no version column."""
    return conn.execute(
        text("INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,"
             "expected_digest,expected_size,expires_at) VALUES (:p,:a,:c,'source',:k,:d,10,now()) RETURNING id"),
        {"p": world["project_id"], "a": world["asset_id"], "c": world["account_id"], "k": key,
         "d": DIGEST}).scalar_one()


def test_one_key_and_no_version_is_one_intent(engine) -> None:  # type: ignore[no-untyped-def]
    """The guarantee the packed string gave, and the one a plain unique pair would lose."""
    world = make_world(engine)
    with engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/a")
    with pytest.raises(IntegrityError), engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/a")


def test_one_key_may_hold_several_versions(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/a", "v1")
        _intent(c, world, "projects/x/artifacts/a", "v2")
    with engine.begin() as c:
        assert c.execute(text("SELECT count(*) FROM upload_intents WHERE object_key='projects/x/artifacts/a'")).scalar() == 2


def test_one_key_and_one_version_is_one_intent(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/a", "v1")
    with pytest.raises(IntegrityError), engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/a", "v1")


def test_the_migration_splits_a_packed_key_and_leaves_an_unpacked_one_alone(fresh_db_url) -> None:  # type: ignore[no-untyped-def]
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0039")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    with engine.begin() as c:
        _intent_before_the_migration(c, world, "projects/x/artifacts/packed@v1")
        _intent_before_the_migration(c, world, "projects/x/artifacts/plain")
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        rows = dict(c.execute(text("SELECT object_key, object_version FROM upload_intents")).all())
    assert rows == {"projects/x/artifacts/packed": "v1", "projects/x/artifacts/plain": None}
    engine.dispose()


def test_the_migration_refuses_rather_than_collapsing_two_rows_onto_one_pair(fresh_db_url) -> None:  # type: ignore[no-untyped-def]
    """Two rows that would become one pair: the choice between them is a person's, so the migration stops."""
    cfg = alembic_config(fresh_db_url)
    command.upgrade(cfg, "0039")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    with engine.begin() as c:  # the old constraint is what stops this today; without it, the data can arrive this way
        c.execute(text("ALTER TABLE upload_intents DROP CONSTRAINT uq_upload_intents_object_key"))
        _intent_before_the_migration(c, world, "projects/x/artifacts/a@v1")
        _intent_before_the_migration(c, world, "projects/x/artifacts/a@v1")
    with pytest.raises(RuntimeError, match="would put several rows on one"):
        command.upgrade(cfg, "head")
    with engine.begin() as c:  # nothing was written
        assert c.execute(text("SELECT count(*) FROM upload_intents")).scalar() == 2
        assert c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name='upload_intents' "
                              "AND column_name='object_version'")).scalar() == 0
    engine.dispose()
