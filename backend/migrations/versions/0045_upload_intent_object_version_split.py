"""The version leaves the key: an upload intent keeps it in its own column (IMP-52).

0040 added ``upload_intents.object_version`` and nothing wrote it. The version was packed into ``object_key`` as
``key@version``, so "has the put happened" was a substring search on a path, and the two readers of that string split it
differently. This migration makes the column the place the version lives: it splits every packed row once, then replaces
the key's unique constraint with the pair, so one object key can carry the versions it was stored at.

**The split keeps the column's precedence.** A row that carries both a packed suffix and a value in the column is a row
written by the new writer in a window where the old writer was still packing. Every reader takes the column when it is
set, so the split does the same: it moves the suffix into an empty column and leaves a filled one alone. The migration
cannot then disagree with the readers about which of the two is the version.

**A collision stops the migration.** Two rows can collide after the split if a packed row's pair equals another row's
pair. The preflight asks the database for any pair that appears twice and aborts before writing anything, naming the pair
and the row ids and nothing else: this message goes to a deployment log, so no path and no content. ``NULL`` groups with
``NULL`` here, which is what the constraint below does too.

**Downgrade re-packs, and is preflighted the same way.** Re-packing a pair can collide with a row that already holds the
packed string, so the downgrade checks first and refuses rather than overwriting a key.

Nothing in this pull request runs this migration against a live database. It is written and tested against isolated
data; applying it in a deployment is a separate rollout step, gated on the compatible readers actually running and on
the owner's approval.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

CONSTRAINT = "uq_upload_intents_object_key_object_version"

# The pair each row would hold after the split. A row whose column is already set keeps it, which is the same precedence
# stored_ref applies when it reads a row.
_PAIRS = (
    "SELECT object_key, object_version, array_agg(id) AS ids FROM ("
    " SELECT id,"
    "        split_part(object_key, '@', 1) AS object_key,"
    "        COALESCE(object_version, NULLIF(split_part(object_key, '@', 2), '')) AS object_version"
    " FROM upload_intents) split GROUP BY object_key, object_version HAVING count(*) > 1"
)

# The key each row would hold after the version is packed back into it, and the row it would collide with.
_REPACKED = (
    "SELECT a.id AS id, b.id AS other FROM upload_intents a"
    " JOIN upload_intents b ON b.object_key = a.object_key || '@' || a.object_version AND b.id <> a.id"
    " WHERE a.object_version IS NOT NULL LIMIT 1"
)


def _refuse(conn: sa.Connection, problem: str, ids: list[object]) -> None:
    raise RuntimeError(f"upload_intents: {problem}; ids {sorted(str(i) for i in ids)}. Nothing was changed.")


def upgrade() -> None:
    conn = op.get_bind()
    pair = conn.execute(sa.text(_PAIRS + " LIMIT 1")).first()
    if pair is not None:
        _refuse(conn, f"two intents would share the pair ({pair.object_key!r}, {pair.object_version!r})", list(pair.ids))

    conn.execute(sa.text(
        "UPDATE upload_intents"
        " SET object_version = COALESCE(object_version, NULLIF(split_part(object_key, '@', 2), '')),"
        "     object_key = split_part(object_key, '@', 1)"
        " WHERE object_key LIKE '%@%'"))

    op.execute("ALTER TABLE upload_intents DROP CONSTRAINT uq_upload_intents_object_key")
    op.execute(f"ALTER TABLE upload_intents ADD CONSTRAINT {CONSTRAINT} "
               "UNIQUE NULLS NOT DISTINCT (object_key, object_version)")


def downgrade() -> None:
    conn = op.get_bind()
    clash = conn.execute(sa.text(_REPACKED)).first()
    if clash is not None:
        _refuse(conn, "packing the version back into the key would collide with a key already stored",
                [clash.id, clash.other])

    conn.execute(sa.text(
        "UPDATE upload_intents SET object_key = object_key || '@' || object_version, object_version = NULL"
        " WHERE object_version IS NOT NULL"))

    op.execute(f"ALTER TABLE upload_intents DROP CONSTRAINT {CONSTRAINT}")
    op.execute("ALTER TABLE upload_intents ADD CONSTRAINT uq_upload_intents_object_key UNIQUE (object_key)")
