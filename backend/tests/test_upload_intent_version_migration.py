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

from tracex.infrastructure.database import schema  # noqa: F401  (the mirror the migration has to agree with)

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
    # Stay at the revision under test: unrelated later rollbacks must not affect the collision check.
    _at(fresh_db_url, "0047")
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

    assert _revision(engine) == "0047"
    assert _rows(engine) == [(KEY, "v1"), (f"{KEY}@v1", None)]


INDEX = "uq_upload_intents_object_key_object_version"
OLD = "uq_upload_intents_object_key"

def _index(engine) -> tuple[int, bool, str] | None:  # type: ignore[no-untyped-def]
    """The pair index as the database holds it: its oid, whether it is valid, and its definition."""
    with engine.connect() as c:
        row = c.execute(text(
            "SELECT i.indexrelid AS oid, i.indisvalid AS valid, pg_get_indexdef(i.indexrelid) AS definition"
            " FROM pg_index i JOIN pg_class cl ON cl.oid = i.indexrelid"
            " WHERE cl.relname = :n AND i.indrelid = 'upload_intents'::regclass"), {"n": INDEX}).first()
    return None if row is None else (int(row.oid), bool(row.valid), str(row.definition))


def _constraint(engine, name: str) -> str | None:  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        return c.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = :n AND conrelid = 'upload_intents'::regclass"), {"n": name}).scalar()


def _concurrent(engine, sql: str) -> None:  # type: ignore[no-untyped-def]
    """A statement PostgreSQL refuses inside a transaction block, on a connection of its own."""
    url = engine.url.render_as_string(hide_password=False)
    side = create_engine(url, future=True, isolation_level="AUTOCOMMIT")
    try:
        with side.connect() as c:
            c.execute(text(sql))
    finally:
        side.dispose()


def test_an_invalid_index_from_a_failed_build_is_repaired(fresh_db_url: str) -> None:
    """A build that failed on a duplicate leaves an invalid index; the rerun drops that one and builds again."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    first = _intent(engine, world, f"{KEY}@v1")
    # The state a build cancelled halfway leaves: the index exists and PostgreSQL marks it invalid. A build that fails
    # on a duplicate cannot arise here, because two rows sharing one raw pair would already break the old key constraint.
    _concurrent(engine, f"CREATE UNIQUE INDEX CONCURRENTLY {INDEX} ON upload_intents"
                        " (object_key, object_version) NULLS NOT DISTINCT")
    with engine.begin() as c:
        c.execute(text("UPDATE pg_index SET indisvalid = false WHERE indexrelid = :o"), {"o": _index(engine)[0]})
    held = _index(engine)
    assert held is not None and held[1] is False, "an index PostgreSQL marks invalid is the state to repair"

    _at(fresh_db_url, "head")

    repaired = _index(engine)
    assert repaired is not None and repaired[1] is True, "the rerun replaced the invalid index with a valid one"
    assert repaired[0] != held[0], "the invalid index was dropped and a new one built, not reused"
    assert _rows(engine) == [(KEY, "v1")]
    assert "NULLS NOT DISTINCT" in (_constraint(engine, INDEX) or "")
    assert first is not None


def test_a_valid_index_without_its_constraint_is_attached_not_rebuilt(fresh_db_url: str) -> None:
    """A crash between the build and the attach leaves a valid index; the rerun attaches that same index."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    _concurrent(engine, f"CREATE UNIQUE INDEX CONCURRENTLY {INDEX} ON upload_intents"
                        " (object_key, object_version) NULLS NOT DISTINCT")
    built = _index(engine)
    assert built is not None and built[1] is True

    _at(fresh_db_url, "head")

    attached = _index(engine)
    assert attached is not None and attached[0] == built[0], "the index already built is the one the constraint uses"
    assert "NULLS NOT DISTINCT" in (_constraint(engine, INDEX) or "")


def test_an_index_of_another_shape_with_our_name_stops_the_migration(fresh_db_url: str) -> None:
    """An object with the name but not the shape is not ours to drop."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    _concurrent(engine, f"CREATE INDEX CONCURRENTLY {INDEX} ON upload_intents (object_key)")

    with pytest.raises(RuntimeError, match="is not the one this migration builds"):
        _at(fresh_db_url, "head")

    assert _revision(engine) == "0044"
    held = _index(engine)
    assert held is not None and held[2].rstrip().endswith("(object_key)"), \
        "the unrelated index is still there, untouched"


def test_two_packed_rows_at_distinct_versions_split_and_the_pair_holds(fresh_db_url: str) -> None:
    """The shape the old key-only constraint admits and the split would break: one key, two versions, two packed rows."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    _intent(engine, world, f"{KEY}@v2")

    _at(fresh_db_url, "head")

    assert sorted(_rows(engine)) == [(KEY, "v1"), (KEY, "v2")]
    assert "NULLS NOT DISTINCT" in (_constraint(engine, INDEX) or "")
    assert _constraint(engine, OLD) is None, "the key-only constraint is the thing that had to go first"


def test_a_failure_at_the_attach_rolls_back_the_drop_and_the_split(fresh_db_url: str) -> None:
    """The drop, the split and the attach are one transaction: a failure puts the rows and the old constraint back."""
    _at(fresh_db_url, "0044")
    engine = create_engine(fresh_db_url, future=True)
    world = make_world(engine)
    _intent(engine, world, f"{KEY}@v1")
    with engine.begin() as c:
        # A constraint of another kind already holds the name the attach needs, so the attach must fail.
        c.execute(text(f"ALTER TABLE upload_intents ADD CONSTRAINT {INDEX} CHECK (expected_size > 0)"))

    with pytest.raises(Exception, match="already exists"):
        _at(fresh_db_url, "head")

    assert _revision(engine) == "0044"
    assert _rows(engine) == [(f"{KEY}@v1", None)], "the split rolled back with the rest of the transaction"
    assert _constraint(engine, OLD) is not None, "and the old key-only constraint is back"
    held = _index(engine)
    assert held is not None and held[1] is True, "the prebuilt index survives for the next attempt to reuse"
