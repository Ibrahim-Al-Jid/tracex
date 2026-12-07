"""A report carries the ordinal that names its file, stamped at publish and frozen.

A downloaded report is named after the project and the day it was generated, and a second report for the same project
on the same day needs a suffix so one does not overwrite the other. Taking that suffix from whatever rows happen to
exist at download time would let a file's name change later, when an earlier report of the same day is deleted, so the
number is written once, inside the publish transaction, and never recomputed.

``report_date`` is the date the body says it was generated, taken from the stored body for the rows that predate this
migration and from ``created_at`` when a body is not inline. Existing rows are backfilled in that order and numbered
per project and day by ``created_at`` then ``id``, which is the order they were published in. Both columns become NOT
NULL and ``(project_id, report_date, ordinal)`` becomes unique, so two publishes cannot take the same number.

Adding the columns is cheap on a populated table: both are added nullable, backfilled in one statement, then set NOT
NULL, which rewrites nothing because every row already has a value. The unique constraint is added in one transaction, so it
takes a lock that blocks writes to ``reports`` while it builds; on this table that is one index over one row per run.
The publish path takes a row lock on the project before it reads the highest ordinal, so concurrent publishes for one
project serialise rather than collide, and the index is the backstop if that ever slips.
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

BACKFILL_DATE = """
UPDATE reports
   SET report_date = CASE
       WHEN payload_ref LIKE 'inline:%'
        AND substring(payload_ref from 8)::jsonb ? 'generated_at'
       THEN (substring(payload_ref from 8)::jsonb ->> 'generated_at')::timestamptz::date
       ELSE created_at::date
   END
"""

BACKFILL_ORDINAL = """
WITH numbered AS (
    SELECT id, row_number() OVER (PARTITION BY project_id, report_date ORDER BY created_at, id) AS ordinal
      FROM reports
)
UPDATE reports AS r
   SET ordinal = n.ordinal
  FROM numbered AS n
 WHERE r.id = n.id
"""


def upgrade() -> None:
    op.execute("ALTER TABLE reports ADD COLUMN report_date DATE")
    op.execute("ALTER TABLE reports ADD COLUMN ordinal INTEGER")
    op.execute(BACKFILL_DATE)
    op.execute(BACKFILL_ORDINAL)
    op.execute("ALTER TABLE reports ALTER COLUMN report_date SET NOT NULL")
    op.execute("ALTER TABLE reports ALTER COLUMN ordinal SET NOT NULL")
    op.execute("ALTER TABLE reports ADD CONSTRAINT uq_reports_project_date_ordinal "
               "UNIQUE (project_id, report_date, ordinal)")


def downgrade() -> None:
    op.execute("ALTER TABLE reports DROP CONSTRAINT IF EXISTS uq_reports_project_date_ordinal")
    op.execute("ALTER TABLE reports DROP COLUMN IF EXISTS ordinal")
    op.execute("ALTER TABLE reports DROP COLUMN IF EXISTS report_date")
