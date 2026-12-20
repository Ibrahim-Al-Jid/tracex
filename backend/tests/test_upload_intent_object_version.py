"""An upload intent has a column for its object's version, and nothing writes it yet (IMP-52, step 1).

The version is packed into `object_key` with an "@" today and every reader reads it that way, so this step only adds the
column. The split, its duplicate-pair preflight and the `UNIQUE NULLS NOT DISTINCT (object_key, object_version)`
constraint follow once the ingestion and maintenance readers handle both shapes; the step is here so that a migration
that is correct on its own is not made wrong by the window between the two.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from helpers import make_world

DIGEST = "a" * 64


def _intent(conn, world, key: str):  # type: ignore[no-untyped-def]
    return conn.execute(
        text("INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,"
             "expected_digest,expected_size,expires_at) VALUES (:p,:a,:c,'source',:k,:d,10,now()) RETURNING id"),
        {"p": world["project_id"], "a": world["asset_id"], "c": world["account_id"], "k": key,
         "d": DIGEST}).scalar_one()


def test_the_column_exists_and_is_null_for_every_row(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/packed@v1")
        assert c.execute(text("SELECT object_version FROM upload_intents")).scalar() is None


def test_the_packed_key_is_still_the_whole_key_and_still_unique(engine) -> None:  # type: ignore[no-untyped-def]
    """Nothing about the key changes in this step: the guarantee the ingestion path relies on is the one it had."""
    world = make_world(engine)
    with engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/packed@v1")
        assert c.execute(text("SELECT object_key FROM upload_intents")).scalar() == "projects/x/artifacts/packed@v1"
    with pytest.raises(IntegrityError), engine.begin() as c:
        _intent(c, world, "projects/x/artifacts/packed@v1")
