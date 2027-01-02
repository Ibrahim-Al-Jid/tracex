"""Retain the exact object version to remove until its deletion has been acknowledged."""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pending_object_deletions",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("object_ref", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("project_id", "object_ref"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_pending_object_deletions_project_id", "pending_object_deletions", ["project_id"])
    op.create_index("ix_pending_object_deletions_kind_attempt", "pending_object_deletions", ["kind", "last_attempt_at"])


def downgrade() -> None:
    op.execute("LOCK TABLE pending_object_deletions IN ACCESS EXCLUSIVE MODE")
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pending_object_deletions) THEN "
        "RAISE EXCEPTION 'Drain pending object deletions before downgrading 0048'; END IF; END $$;"
    )
    op.drop_table("pending_object_deletions")
