"""The version leaves the key: pair uniqueness first, then one transaction for the drop, the split and the attach (IMP-52).

0040 gave ``upload_intents`` a nullable ``object_version`` with no default, and nothing wrote it. The version was packed
into ``object_key`` as ``key@version``, so "has the put happened" was a substring search on a path. This migration makes
the column the place the version lives, in the only order that does not deadlock against the old constraint.

**Why the index comes before the split.** The old constraint is ``UNIQUE (object_key)`` on the raw column. Two rows that
carry the same key at different versions are two different packed strings, so the old constraint admits them; the moment
both are split they share one ``object_key`` and the old constraint would refuse the second row. Pair uniqueness has to
exist before that can happen, and it has to be built without holding the table exclusively, so it is built first, from
outside a transaction, on the raw columns. Before the split the raw pair is not yet the canonical pair, which is why the
preflight below still runs: the index cannot see two packed rows that converge on one pair.

1. **Refuse a true collision.** Two rows that would land on one canonical pair stop the migration before anything moves,
   naming the pair and the row ids and nothing else, because the message goes to a deployment log. That is the stance
   0044 takes for its own collisions: a person decides, and the migration never picks a winner.
2. **Build the pair index concurrently.** ``CREATE UNIQUE INDEX CONCURRENTLY ... NULLS NOT DISTINCT`` takes SHARE UPDATE
   EXCLUSIVE, which allows reads and writes, and it cannot run inside a transaction block, so it happens in an autocommit
   boundary. A previous attempt can leave it invalid (a build that failed on a duplicate) or valid without the constraint
   (a crash before the attach); both are handled, and an object with our name but another shape stops the migration
   untouched. ``UNIQUE ... NOT VALID`` is not an option: PostgreSQL refuses it for unique constraints.
3. **One transaction: drop the old constraint, split, attach.** The old key-only constraint goes first because it is the
   thing that would refuse a valid distinct-version pair mid-split. Then one UPDATE moves both columns of every packed row
   together, so no row is ever unpacked without its version. Then the prebuilt index is attached as the constraint. The
   three steps commit or roll back as a unit: a failure at the split or the attach puts the rows and the old constraint
   back, and the index survives for the next attempt to reuse.

**What this costs.** The transaction in step 3 holds ACCESS EXCLUSIVE on ``upload_intents`` from the DROP to the commit, so
every read and write of that table queues behind it for the length of the split, and the split is a single statement over
every packed row. That is acceptable only because this plan assumes no live writer during the deployment window: a large
live table would need a different plan, with a bounded backfill and a separate attach, and that plan cannot run while the
old key-only constraint stands.

**Downgrade.** Re-packing the key restores the old shape and the old constraint, and it cannot restore what the upgrade
discarded: the suffix of a row that carried both, and the fact that a row was written before the split rather than after.
It refuses when re-packing would collide with a key that already holds the packed string.

Nothing here is run against a live database by this pull request. Applying it is a deployment step, gated on the
compatible readers actually running and on the owner's approval.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

INDEX = "uq_upload_intents_object_key_object_version"
OLD = "uq_upload_intents_object_key"

# One statement, both columns, every packed row: the key and the version move together or the row does not move at all.
_SPLIT = (
    "UPDATE upload_intents"
    " SET object_version = COALESCE(object_version, NULLIF(split_part(object_key, '@', 2), '')),"
    "     object_key = split_part(object_key, '@', 1)"
    " WHERE object_key LIKE '%@%'"
)

# The pair each row would hold after the split. A row whose column is already set keeps it, which is what _SPLIT writes
# and what stored_ref reads. NULL groups with NULL here, the same way the constraint does.
_PAIRS = (
    "SELECT object_key, object_version, array_agg(id) AS ids FROM ("
    " SELECT id,"
    "        split_part(object_key, '@', 1) AS object_key,"
    "        COALESCE(object_version, NULLIF(split_part(object_key, '@', 2), '')) AS object_version"
    " FROM upload_intents) split GROUP BY object_key, object_version HAVING count(*) > 1"
)

_REPACKED = (
    "SELECT a.id AS id, b.id AS other FROM upload_intents a"
    " JOIN upload_intents b ON b.object_key = a.object_key || '@' || a.object_version AND b.id <> a.id"
    " WHERE a.object_version IS NOT NULL LIMIT 1"
)

_INDEX_STATE = (
    "SELECT i.indisvalid AS valid, pg_get_indexdef(i.indexrelid) AS definition"
    " FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
    " WHERE c.relname = :name AND i.indrelid = 'upload_intents'::regclass"
)


def _refuse_collisions(conn: sa.Connection) -> None:
    pair = conn.execute(sa.text(_PAIRS + " LIMIT 1")).first()
    if pair is not None:
        ids = sorted(str(i) for i in pair.ids)
        raise RuntimeError(
            f"upload_intents: two intents would share the pair ({pair.object_key!r}, {pair.object_version!r});"
            f" ids {ids}. Nothing was changed.")


def _index_state(conn: sa.Connection) -> tuple[bool, str] | None:
    row = conn.execute(sa.text(_INDEX_STATE), {"name": INDEX}).first()
    return None if row is None else (bool(row.valid), str(row.definition))


def _is_the_expected_index(definition: str) -> bool:
    """The index this migration builds, by the columns and the property it must carry."""
    text_ = " ".join(definition.split()).lower()
    return "(object_key, object_version)" in text_ and "nulls not distinct" in text_ and "unique index" in text_


def _build_index(conn: sa.Connection) -> None:
    """Build the pair index concurrently, or accept and repair the states a previous attempt can leave.

    Runs inside an autocommit boundary: neither CREATE INDEX CONCURRENTLY nor DROP INDEX CONCURRENTLY may run in a
    transaction block.
    """
    state = _index_state(conn)
    if state is not None:
        valid, definition = state
        if not _is_the_expected_index(definition):
            raise RuntimeError(
                f"upload_intents: an index named {INDEX} exists and is not the one this migration builds"
                f" ({definition}). Nothing was changed.")
        if valid:
            return  # a previous attempt built it and stopped before the attach
        conn.execute(sa.text(f"DROP INDEX CONCURRENTLY {INDEX}"))  # ours, and invalid: a build that failed
    conn.execute(sa.text(
        f"CREATE UNIQUE INDEX CONCURRENTLY {INDEX} ON upload_intents (object_key, object_version)"
        " NULLS NOT DISTINCT"))


def _has_unique_constraint(conn: sa.Connection, name: str, shape: str) -> bool:
    """True when a *unique* constraint of that name holds that shape, not merely something with the same name.

    A check constraint can carry the name this migration attaches, and treating it as the pair constraint would skip
    the attach and leave the table with no pair uniqueness at all.
    """
    row = conn.execute(sa.text(
        "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint"
        " WHERE conname = :n AND conrelid = 'upload_intents'::regclass AND contype = 'u'"),
        {"n": name}).first()
    return row is not None and shape in " ".join(str(row.definition).split())


def upgrade() -> None:
    conn = op.get_bind()

    _refuse_collisions(conn)

    with op.get_context().autocommit_block():
        _build_index(conn)

    # One transaction from here: the drop, the split and the attach commit together or not at all.
    if _has_unique_constraint(conn, OLD, "(object_key)"):
        op.execute(f"ALTER TABLE upload_intents DROP CONSTRAINT {OLD}")
    conn.execute(sa.text(_SPLIT))
    if not _has_unique_constraint(conn, INDEX, "(object_key, object_version)"):
        op.execute(f"ALTER TABLE upload_intents ADD CONSTRAINT {INDEX} UNIQUE USING INDEX {INDEX}")


def downgrade() -> None:
    conn = op.get_bind()
    clash = conn.execute(sa.text(_REPACKED)).first()
    if clash is not None:
        ids = sorted([str(clash.id), str(clash.other)])
        raise RuntimeError(
            "upload_intents: packing the version back into the key would collide with a key already stored;"
            f" ids {ids}. Nothing was changed.")

    conn.execute(sa.text(
        "UPDATE upload_intents SET object_key = object_key || '@' || object_version, object_version = NULL"
        " WHERE object_version IS NOT NULL"))

    if _has_unique_constraint(conn, INDEX, "(object_key, object_version)"):
        op.execute(f"ALTER TABLE upload_intents DROP CONSTRAINT {INDEX}")
    if not _has_unique_constraint(conn, OLD, "(object_key)"):
        op.execute(f"ALTER TABLE upload_intents ADD CONSTRAINT {OLD} UNIQUE (object_key)")
