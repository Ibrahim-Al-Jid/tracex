"""The version moves out of the key once, and the key's constraint becomes the pair (IMP-52).

0045 is the half a unit test cannot reach: it rewrites the rows that already exist and swaps the constraint that keeps
one intent per stored object. The tests here build a database at 0044, write rows the old writer would have written,
and run the migration over them; nothing touches a live database.
"""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from tests.conftest import alembic_config
from tests.helpers import make_world

DIGEST = "a" * 64
KEY = "projects/00000000-0000-0000-0000-000000000000/uploads/intent.zip"


def _at(url: str, revision: str) -> None:
    command.upgrade(alembic_config(url), revision)


def _insert(c, world, key: str, column: str | None = None, state: str = "pending"):  # type: ignore[no-untyped-def]
    """One intent row, written the way the code at that revision would have written it."""
    return c.execute(text(
        "INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,object_version,"
        "expected_digest,expected_size,expires_at,state) "
        "VALUES (:p,:a,:c,'zip',:k,:v,:d,10,now(),:s) RETURNING id"),
        {"p": world["project_id"], "a": world["asset_id"], "c": world["account_id"], "k": key, "v": column,
         "d": DIGEST, "s": state}).scalar_one()


def _intent(engine, world, key: str, column: str | None = None, state: str = "pending"):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return _insert(c, world, key, column, state)


def _rows(engine) -> list[tuple[str, str | None]]:  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        return [(str(r.object_key), r.object_version)
                for r in c.execute(text("SELECT object_key, object_version FROM upload_intents ORDER BY object_key"))]


def _revision(engine) -> str:  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        return str(c.execute(text("SELECT version_num FROM alembic_version")).scalar_one())


def _head(fresh_db_url: str):  # type: ignore[no-untyped-def]
    _at(fresh_db_url, "head")
    engine = create_engine(fresh_db_url, future=True)
    return engine, make_world(engine)


def test_the_split_moves_every_packed_row_into_the_column(fresh_db_url: str) -> None:
    """A row the old writer stored carries key@version; after the migration the two are separate values."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    _intent(engine, world, "projects/00000000-0000-0000-0000-000000000000/uploads/other.zip")

    _at(fresh_db_url, "head")

    assert _rows(engine) == [(KEY, "v1"),
                             ("projects/00000000-0000-0000-0000-000000000000/uploads/other.zip", None)]


def test_a_row_that_carries_both_keeps_the_column(fresh_db_url: str) -> None:
    """The column wins over the packed suffix, which is the precedence every reader applies."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@packed", column="in-the-column")

    _at(fresh_db_url, "head")

    assert _rows(engine) == [(KEY, "in-the-column")]


def test_a_colliding_pair_stops_the_migration_and_changes_nothing(fresh_db_url: str) -> None:
    """Two rows that would share one pair are a person's decision, not something a migration may guess."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    _intent(engine, world, KEY, column="v1")

    with pytest.raises(RuntimeError, match="would share the pair"):
        _at(fresh_db_url, "head")

    assert _revision(engine) == "0044"
    assert _rows(engine) == [(KEY, "v1"), (f"{KEY}@v1", None)]


def test_the_pair_constraint_holds_one_intent_per_stored_object(fresh_db_url: str) -> None:
    """After the migration a key can carry the versions it was stored at, and only one intent per version."""
    engine, world = _head(fresh_db_url)
    _intent(engine, world, KEY, column="v1")
    _intent(engine, world, KEY, column="v2")  # the same key at a second version is a different stored object
    with pytest.raises(IntegrityError), engine.begin() as c:
        _insert(c, world, KEY, column="v1")
    # A null version is one stored object too: two intents that have stored nothing yet cannot share the key.
    _intent(engine, world, "projects/00000000-0000-0000-0000-000000000000/uploads/pending.zip")
    with pytest.raises(IntegrityError), engine.begin() as c:
        _insert(c, world, "projects/00000000-0000-0000-0000-000000000000/uploads/pending.zip")


def test_downgrade_packs_the_version_back_and_restores_the_key_constraint(fresh_db_url: str) -> None:
    engine, world = _head(fresh_db_url)
    _intent(engine, world, KEY, column="v1")

    command.downgrade(alembic_config(fresh_db_url), "0044")

    assert _rows(engine) == [(f"{KEY}@v1", None)]
    with pytest.raises(IntegrityError), engine.begin() as c:
        _insert(c, world, f"{KEY}@v1")


def test_downgrade_refuses_when_packing_back_would_collide(fresh_db_url: str) -> None:
    """A key that already holds the packed string is not overwritten on the way back."""
    engine, world = _head(fresh_db_url)
    _intent(engine, world, KEY, column="v1")
    _intent(engine, world, f"{KEY}@v1")

    with pytest.raises(RuntimeError, match="would collide"):
        command.downgrade(alembic_config(fresh_db_url), "0044")

    assert _revision(engine) == "0045"
    assert _rows(engine) == [(KEY, "v1"), (f"{KEY}@v1", None)]
