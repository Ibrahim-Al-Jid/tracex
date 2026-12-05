"""A snapshot records what the scan excluded, with the reason.

The report already carries the exclusions (the plan's and the snapshot's) because they are computed while the scan
runs, but nothing stored them: the inventory route reads only stored rows, so the screen that shows what a review
looked at could not show what it left out and why. The column is JSONB, one object per excluded path
(``{"path": ..., "reason": ...}``), defaulting to an empty array so snapshots written before this column read as
"nothing excluded" rather than as unknown.
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE source_snapshots ADD COLUMN exclusions JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE source_snapshots DROP COLUMN exclusions")
