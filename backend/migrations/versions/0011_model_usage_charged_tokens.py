"""Store the tokens the review was charged for each model call.

A call whose outcome is unknown keeps its reservation, and a call the provider rejected is released.
Reported usage alone cannot show either, so the table needs the charge itself for its rows to add up
to the review budget.

The table has never been written: nothing in the running application supplies a usage sink yet, so
there are no rows and nothing to backfill. The default exists only so the NOT NULL column can be added
to an empty table; for a row that exists, 0 means the call was charged nothing.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE model_usage ADD COLUMN charged_tokens BIGINT NOT NULL DEFAULT 0, "
        "ADD CONSTRAINT ck_model_usage_charged_tokens_nonnegative CHECK (charged_tokens >= 0)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE model_usage DROP CONSTRAINT ck_model_usage_charged_tokens_nonnegative, DROP COLUMN charged_tokens")
