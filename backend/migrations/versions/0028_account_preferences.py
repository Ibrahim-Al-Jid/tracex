"""Add usernames and default review models to existing accounts."""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE accounts ADD COLUMN username TEXT, ADD COLUMN default_model JSONB")
    op.create_unique_constraint("uq_accounts_username", "accounts", ["username"])


def downgrade() -> None:
    op.drop_constraint("uq_accounts_username", "accounts", type_="unique")
    op.execute("ALTER TABLE accounts DROP COLUMN username, DROP COLUMN default_model")
