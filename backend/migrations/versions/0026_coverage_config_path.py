"""A coverage record says which config file shaped its verdict.

A check whose tool runs with a config file - gitleaks with its TOML, and whatever else ships one - produces a verdict
that depends on that file. The dispatcher resolves the file from the checks that declare it and refuses rather than
falling back to a shared path, but until now the resolution was not written anywhere a reader of a report could see: the
tool run carried a digest of the pack, and a digest cannot be read back into a path.

So the record keeps the path, repository-relative, exactly as the dispatcher resolved it. It is nullable on purpose:
NULL means the check's tool reads no config file, which is a different fact from "this run predates the column". Rows
written before this migration are NULL and stay NULL - the column starts recording what it can prove from the moment it
exists, and nothing backfills a path it cannot know.

Adding a nullable column with no default and no rewrite is a catalogue change only, so this is cheap on a populated
table.
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE coverage_records ADD COLUMN config_path TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE coverage_records DROP COLUMN IF EXISTS config_path")
