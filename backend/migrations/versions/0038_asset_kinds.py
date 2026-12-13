"""An asset's kind is a declared vocabulary, not a single value written into the insert.

`assets.kind` has held one value since the core schema: `source`, because the insert spelled it and the CHECK allowed
nothing else. The contract had no field for it either, so a caller could not say what they were adding even if the
database had allowed it. The plan names `url` and `openapi` as the kinds intake will add, and `schema.py` said so in a
comment beside the check - a promise the database forbade.

The check is replaced with the same list the schema module and the assets service now read, so the database, the
contract and the service cannot disagree about what a kind may be. Nothing is backfilled: every existing row is a
`source`, which the new check still allows.
"""

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

KINDS = ("source", "url", "openapi")


def upgrade() -> None:
    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_kind")
    op.execute("ALTER TABLE assets ADD CONSTRAINT ck_assets_kind CHECK (kind IN "
               f"({', '.join(repr(k) for k in KINDS)}))")


def downgrade() -> None:
    """Put the one-value check back.

    A database that holds an asset of a kind the old check forbids refuses this, and that is the honest answer: the
    alternative is deleting somebody's asset to make a schema change go through. The rollback check runs on an empty
    database, where there is nothing to refuse.
    """
    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_kind")
    op.execute("ALTER TABLE assets ADD CONSTRAINT ck_assets_kind CHECK (kind IN ('source'))")
