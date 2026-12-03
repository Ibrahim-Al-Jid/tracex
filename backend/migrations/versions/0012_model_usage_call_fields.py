"""Store the call fields the usage sink is handed, so a row says what was called and how it ended.

The writer was handed provider, model, status, a safe error code and a duration, and stored none of
them; a stored row could not say which model was called or whether the call failed. It also wrote our
own logical request UUID into a column named ``provider_request_ref``, which promised a reconciliation
with a provider-side reference that the value cannot support. This migration widens the table and
renames that column to what it holds.

The table has never been written: nothing in the running application supplies a usage sink yet, so
there are no rows to backfill. The defaults exist only so the NOT NULL columns can be added to an
empty table, and are dropped again in the same migration.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
