"""A tool run records the digest of the output it stored.

``tool_runs`` kept the key and the version of a tool's raw output and no digest of the bytes, while the archive, the
source snapshot, the evidence and the export rows each carry one. A verifying read of tool output therefore had nothing
to compare against (ERR-18), and the only trace was the version name: a 16-hex prefix of the digest, which reads as a
digest and is not one.

The column is nullable and nothing is backfilled. A row written before this migration has no full digest anywhere, and
the prefix in the version name is not one; writing it into a column a reader trusts would turn a truncated check into a
claimed verification. A null says what is true - this output was stored before the column existed, or was never stored -
and a reader treats it as unverified rather than as a mismatch. The writer that stores the output fills it.
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

#: The name the schema module's convention gives it (``ck_%(table_name)s_%(constraint_name)s``), written out because a
#: migration states the constraint it adds rather than leaving the name to whatever the operation happens to build.
DIGEST_SHA256 = "ck_tool_runs_output_digest_sha256"


def upgrade() -> None:
    # Raw statements, as the rest of this chain writes them: ``op.create_check_constraint`` runs the name through the
    # metadata's naming convention a second time, which produced ``ck_tool_runs_ck_tool_runs_output_digest_sha256`` and
    # a database whose constraint the schema module does not declare.
    op.execute("ALTER TABLE tool_runs ADD COLUMN output_digest text")
    op.execute(f"ALTER TABLE tool_runs ADD CONSTRAINT {DIGEST_SHA256} CHECK (output_digest ~ '^[0-9a-f]{{64}}$')")


def downgrade() -> None:
    op.execute(f"ALTER TABLE tool_runs DROP CONSTRAINT {DIGEST_SHA256}")
    op.execute("ALTER TABLE tool_runs DROP COLUMN output_digest")
