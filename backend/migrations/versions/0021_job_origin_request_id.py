"""A job records the request id of the API request that created it.

The worker has no inbound request, so it logs under ``job-<job id>``. Following one scan from the HTTP request that asked
for it to the job that ran it needed a link, and the only place to put one is the job row, which both sides can read.

``jobs.request_id`` is the id the API returned in ``X-Request-Id`` for the scan-creating request. It is nullable: a job
created before this column existed, or outside a request, has none. It is a correlation id that the API already returns to
the caller and writes to its logs, so it adds no new data about a person or about code. It is not indexed: it is read with
the job row, never searched by.
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE jobs ADD COLUMN request_id TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP COLUMN request_id")
