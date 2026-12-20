"""An upload intent gets a column for its object's version.

The first of three steps, and it is deliberately the smallest: the column exists, nullable, with no default and nothing
written to it. ``upload_intents.object_key`` still carries a key, or a key and a version with an "@" between them, and
every reader still reads it that way, so this migration changes no behaviour and no data.

**Why it is split.** Moving the version out of the key changes what the ingestion path and the maintenance pass read.
They have to handle both shapes before a row is rewritten, or an intent that has been written to reads as one that has
not (``"@" in intent.object_key`` is how the upload path asks). The split, the duplicate-pair preflight and the
``UNIQUE NULLS NOT DISTINCT (object_key, object_version)`` constraint follow in a later migration, once those readers are
in ``main``. Keeping the whole change here would have made a migration that is correct on its own and wrong in the window
between the two.
"""

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE upload_intents ADD COLUMN object_version text")


def downgrade() -> None:
    op.execute("ALTER TABLE upload_intents DROP COLUMN object_version")
