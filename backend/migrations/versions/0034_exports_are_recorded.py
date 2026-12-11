"""An export is recorded, and the table allows the format that ships.

`exports` was declared with `CHECK format IN ('json')` and no writer, while the PDF route has been serving a second
format since it landed. The constraint now allows both, and the row carries the account that downloaded it: an export
is something a user hands to someone else, and "what did we send them" has to have an answer.

`object_ref` names the report the document was built from; `digest` is the digest of the delivered bytes, so a copy in
someone else's hands can be matched against the report as it stood. One row per report and format, replaced on each
download, because the question is what the current export of that report is, not how many times it was fetched; the
audit table records each fetch.
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("exports", sa.Column("actor_id", sa.UUID(), nullable=False))
    op.create_foreign_key("fk_exports_actor_id_accounts", "exports", "accounts", ["actor_id"], ["id"],
                          ondelete="RESTRICT")
    op.create_index("ix_exports_actor_id", "exports", ["actor_id"])
    op.execute("ALTER TABLE exports DROP CONSTRAINT IF EXISTS ck_exports_format")
    op.execute("ALTER TABLE exports ADD CONSTRAINT ck_exports_format CHECK (format IN ('json', 'pdf'))")


def downgrade() -> None:
    op.execute("DELETE FROM exports WHERE format <> 'json'")
    op.execute("ALTER TABLE exports DROP CONSTRAINT IF EXISTS ck_exports_format")
    op.execute("ALTER TABLE exports ADD CONSTRAINT ck_exports_format CHECK (format IN ('json'))")
    op.drop_index("ix_exports_actor_id", table_name="exports")
    op.drop_constraint("fk_exports_actor_id_accounts", "exports", type_="foreignkey")
    op.drop_column("exports", "actor_id")
