"""Store the call fields the usage sink is handed, so a row says what was called and how it ended.

The writer was handed provider, model, status, a safe error code and a duration, and stored none of
them; a stored row could not say which model was called or whether the call failed. It also wrote our
own logical request UUID into a column named ``provider_request_ref``, which promised a reconciliation
with a provider-side reference that the value cannot support. This migration widens the table and
renames that column to what it holds.

The table has never been written: nothing in the running application supplies a usage sink yet, so
there are no rows to backfill. This migration therefore requires an empty ``model_usage`` table and
refuses to run on one that has rows. The rows are append-only (immutability trigger, migration 0002),
so they cannot be backfilled here, and a default of provider '' and status 'error' would write a
statement about a call that nobody recorded. The existing ``provider_request_ref`` is nullable, so
the final NOT NULL on ``request_id`` would also fail on any row without one. The defaults below exist
only so the NOT NULL columns can be added to an empty table, and are dropped again in the same migration.
A database that already holds rows needs a deliberate, reviewed backfill migration written for it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    rows = op.get_bind().execute(sa.text("SELECT count(*) FROM model_usage")).scalar_one()
    if rows:
        raise RuntimeError(
            f"Migration 0012 requires an empty model_usage table, but it holds {rows} row(s). "
            "The rows are append-only and carry no provider, model, status or request id to backfill; "
            "write a reviewed backfill migration for this database instead of running 0012 as it is."
        )
    op.execute(
        "ALTER TABLE model_usage "
        "ADD COLUMN provider TEXT NOT NULL DEFAULT '', "
        "ADD COLUMN model TEXT, "
        "ADD COLUMN status TEXT NOT NULL DEFAULT 'error', "
        "ADD COLUMN error_code TEXT, "
        "ADD COLUMN duration_ms INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE model_usage "
        "ALTER COLUMN provider DROP DEFAULT, "
        "ALTER COLUMN status DROP DEFAULT, "
        "ALTER COLUMN duration_ms DROP DEFAULT"
    )
    op.execute(
        "ALTER TABLE model_usage "
        "ADD CONSTRAINT ck_model_usage_status CHECK (status IN ('completed', 'error', 'cancelled')), "
        "ADD CONSTRAINT ck_model_usage_duration_nonnegative CHECK (duration_ms >= 0)"
    )
    op.execute("ALTER TABLE model_usage RENAME COLUMN provider_request_ref TO request_id")
    op.execute("ALTER TABLE model_usage ALTER COLUMN request_id SET NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE model_usage ALTER COLUMN request_id DROP NOT NULL")
    op.execute("ALTER TABLE model_usage RENAME COLUMN request_id TO provider_request_ref")
    op.execute(
        "ALTER TABLE model_usage "
        "DROP CONSTRAINT ck_model_usage_duration_nonnegative, "
        "DROP CONSTRAINT ck_model_usage_status"
    )
    op.execute(
        "ALTER TABLE model_usage "
        "DROP COLUMN duration_ms, "
        "DROP COLUMN error_code, "
        "DROP COLUMN status, "
        "DROP COLUMN model, "
        "DROP COLUMN provider"
    )
