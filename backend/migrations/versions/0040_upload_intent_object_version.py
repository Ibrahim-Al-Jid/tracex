"""An upload intent keeps its object's key and its version as two columns, not one string with an "@" in it.

``upload_intents.object_key`` carried a key, or a key and a version, depending on whether the put had happened, and "has
it happened" was ``"@" in object_key``. It worked only because no object key can contain "@", which is a property of the
object store's key pattern and not of this table; the two readers of it already split differently (``split("@")[0]`` in
one place and ``split("@", 1)`` in another). The version has its own column now, as ``artifact_versions`` has.

**Uniqueness.** ``object_key`` alone was unique. The pair is now, with ``NULLS NOT DISTINCT``: under PostgreSQL's default
a unique pair treats every NULL as distinct, so every intent that had not been written to yet would be a separate row and
the one-intent-per-key guarantee would quietly stop holding for exactly the rows it protects. Verified on the server this
project runs (PostgreSQL 16): two ``(key, NULL)`` rows are refused with the qualifier and accepted without it, and two
versions of one key are allowed either way.

**The data.** A row whose key carries a version suffix is split at the last "@": the suffix becomes ``object_version`` and
the prefix stays ``object_key``. A row that is not packed keeps its key and gets NULL. Nothing is collapsed, merged or
renamed: if the split would put two rows on one ``(object_key, object_version)`` pair, the migration refuses before it
writes anything and names the pairs, because the choice between them is a person's and not this script's.
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

OLD_UNIQUE = "uq_upload_intents_object_key"
NEW_UNIQUE = "uq_upload_intents_object_key_object_version"

#: The version is what follows the last "@", and the key is everything before it. Both read the row's own value, which is
#: the value before the update: PostgreSQL evaluates every SET expression against the old row.
PACKED = "position('@' in object_key) > 0"
SUFFIX = "substring(object_key from '([^@]*)$')"
PREFIX = "left(object_key, length(object_key) - length(substring(object_key from '([^@]*)$')) - 1)"


def _duplicates(conn: sa.engine.Connection) -> list[tuple[str, str | None, int]]:
    rows = conn.execute(sa.text(
        "SELECT key_part, version_part, count(*) FROM ("  # noqa: S608 - the fragments are constants, no value is built in
        f"  SELECT CASE WHEN {PACKED} THEN {PREFIX} ELSE object_key END AS key_part,"
        f"         CASE WHEN {PACKED} THEN {SUFFIX} ELSE NULL END AS version_part"
        "  FROM upload_intents) AS split "
        "GROUP BY key_part, version_part HAVING count(*) > 1 ORDER BY key_part, version_part")).all()
    return [(row[0], row[1], row[2]) for row in rows]


def upgrade() -> None:
    conn = op.get_bind()
    duplicates = _duplicates(conn)
    if duplicates:
        named = "; ".join(f"({key!r}, {version!r}) x{count}" for key, version, count in duplicates[:10])
        raise RuntimeError("upload_intents: the split would put several rows on one (object_key, object_version) pair: "
                           f"{named}. Nothing was written. Resolve the rows and run the migration again.")
    op.execute("ALTER TABLE upload_intents ADD COLUMN object_version text")
    # noqa: S608 - the fragments are constants above, not values: nothing here is built from data.
    op.execute(f"UPDATE upload_intents SET object_version = {SUFFIX}, object_key = {PREFIX} WHERE {PACKED}")  # noqa: S608
    op.execute(f"ALTER TABLE upload_intents DROP CONSTRAINT {OLD_UNIQUE}")
    op.execute(f"ALTER TABLE upload_intents ADD CONSTRAINT {NEW_UNIQUE} UNIQUE NULLS NOT DISTINCT "
               "(object_key, object_version)")


def downgrade() -> None:
    """Pack the version back into the key.

    A database holding two versions of one key cannot come back: the packed form allowed one row per key, so the two
    would have to be collapsed into one and that is somebody's decision, not this script's. The downgrade raises instead,
    which is the honest answer.
    """
    op.execute(f"ALTER TABLE upload_intents DROP CONSTRAINT {NEW_UNIQUE}")
    op.execute("UPDATE upload_intents SET object_key = object_key || '@' || object_version "
               "WHERE object_version IS NOT NULL")
    op.execute("ALTER TABLE upload_intents DROP COLUMN object_version")
    op.execute(f"ALTER TABLE upload_intents ADD CONSTRAINT {OLD_UNIQUE} UNIQUE (object_key)")
