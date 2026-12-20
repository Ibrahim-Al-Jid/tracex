"""A tool run records a digest of its output before the record is scrubbed and cut.

The raw output is redacted and truncated at the byte limit with a marker, and the digest the row carries covers the bytes
that were *stored*. So a disputed finding cannot be proved against what the tool actually wrote once the cut fell inside
the part that mattered (IMP-21). This column holds the digest of the whole output, taken before the scrub and the cut.

**Two digests, and neither is derived from the other.** ``output_digest`` is the SHA-256 of the exact bytes in the object
store, which is what a verifying read compares against (ERR-18). ``untruncated_output_digest`` is the SHA-256 of the
tool's full output, which is what a person checks a finding against. A reader must not compute one from the other.

**Only the digest.** The unredacted text is not kept anywhere for this: the digest is the whole point, because it lets
the unredacted output be thrown away and still be proved later.

Nothing is backfilled: a row written before this column has no digest of an output nobody kept, and null says exactly
that. The writer is the dispatch step's, and it fills the column when it lands.
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

NAME = "ck_tool_runs_untruncated_output_digest_sha256"


def upgrade() -> None:
    op.execute("ALTER TABLE tool_runs ADD COLUMN untruncated_output_digest text")
    op.execute(f"ALTER TABLE tool_runs ADD CONSTRAINT {NAME} CHECK (untruncated_output_digest ~ '^[0-9a-f]{{64}}$')")


def downgrade() -> None:
    op.execute(f"ALTER TABLE tool_runs DROP CONSTRAINT {NAME}")
    op.execute("ALTER TABLE tool_runs DROP COLUMN untruncated_output_digest")
