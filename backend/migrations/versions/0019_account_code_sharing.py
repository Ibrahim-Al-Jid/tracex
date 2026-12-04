"""An account can allow its source text to be sent to a model provider, and the default is no.

ADR-033 recorded the gap: ``share_code`` was an argument the caller had to supply, and passing ``True``
unconditionally would have defeated the control, so the context builder sent no source at all and D7's
"code sharing" item stayed open. This is where the choice lives: one boolean on the account, false for every
existing row, read by the worker when it builds a run's seam.

False is the only safe default. It is also what every scan created before this column existed means, so no
scan changes behaviour when this migration runs.
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE accounts ADD COLUMN share_code_with_models BOOLEAN DEFAULT false NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE accounts DROP COLUMN share_code_with_models")
