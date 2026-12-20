"""An artifact version is ordered by something that means "after", not by a random id.

A scan pins the newest version of its asset when it is requested. "Newest" was `ORDER BY created_at DESC, id DESC`, and
`id` is `gen_random_uuid()`: two versions written in the same transaction share `created_at` to the microsecond, so the
tie-break was whichever UUID sorted higher and a scan could pin the older of the two (ERR-12). The comment beside the
query said "the newest", which was not true.

`seq` is a monotonic identity column, the pattern `finding_dispositions.seq` already uses for the same reason. The order
becomes `(created_at, seq)`, so "newest" is the last row written and two versions created in one transaction are ordered
by the order they were written in.

Existing rows get their sequence from the identity when the column is added, in whatever order the table is read: an old
row's `seq` says nothing about when it was written, and it does not need to. `created_at` still decides first, and the
only rows where `seq` decides are ones whose timestamps are equal, which is the case this column exists for.
"""

from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE artifact_versions ADD COLUMN seq bigint GENERATED ALWAYS AS IDENTITY NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE artifact_versions DROP COLUMN seq")
