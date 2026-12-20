"""An assessment is ordered by something that means "after", not by a random id.

The finding list shows one assessment per occurrence, the newest. "Newest" was `ORDER BY created_at DESC, id DESC`, and
`id` is `gen_random_uuid()`: two assessments written in one transaction share `created_at` to the microsecond, so the
tie-break was whichever UUID sorted higher and the list could show the older of the two (IMP-53, UNC-07). The test that
writes both in one transaction failed three runs in six, which is what a coin flip looks like.

`seq` is a monotonic ordering column, the pattern `finding_dispositions.seq` and `artifact_versions.seq` already use for
the same reason, so the lane answers "newest" one way rather than two. The order becomes `(created_at, seq)`, so the
newest is the last row written and two assessments created in one transaction are ordered by the order they were written
in. Nothing else in the schema moves, and no writer changes: the identity default fills the column.

**Existing rows.** They are numbered deterministically in ascending `created_at`, then in their existing UUID order. That
preserves the winner the old read would have chosen for a historical tie; it does not claim to recover the order the rows
were really inserted in, which the table never recorded. So a pre-migration row's `seq` means "its place in that
deterministic ordering", and for the rows whose timestamps are equal it is stable rather than known to be the real
insertion order. Rows written after this migration get the order they were written in.
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE risk_assessments ADD COLUMN seq bigint")
    op.execute("WITH ordered AS (SELECT id, row_number() OVER (ORDER BY created_at, id) AS n FROM risk_assessments) "
               "UPDATE risk_assessments r SET seq = o.n FROM ordered o WHERE o.id = r.id")
    op.execute("ALTER TABLE risk_assessments ALTER COLUMN seq SET NOT NULL")
    following = op.get_bind().execute(sa.text("SELECT coalesce(max(seq), 0) + 1 FROM risk_assessments")).scalar()
    op.execute(f"ALTER TABLE risk_assessments ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY "
               f"(START WITH {following})")


def downgrade() -> None:
    op.execute("ALTER TABLE risk_assessments DROP COLUMN seq")
