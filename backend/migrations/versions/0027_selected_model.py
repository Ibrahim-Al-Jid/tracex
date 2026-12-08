"""Pin the selected model and provider profile for a review."""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE review_runs ADD COLUMN selected_model JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE review_runs DROP COLUMN selected_model")
