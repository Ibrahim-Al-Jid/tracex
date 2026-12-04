"""A scan records the model connection it was created with.

D5's line is "the planner picks the connection and the specialists when the scan is created". The specialists are
picked by the Analysis Lead at run time from the observations the run produced; the connection cannot be, because it
belongs to the account and has to be chosen before the run exists, and because a scan that was created with no model
must not quietly acquire one later.

``review_runs.model_connection_id`` is that choice. It is nullable on purpose: a scan created by an account with no
verified connection is the deterministic-only scan every scan was before this column existed, and the run says so in
its coverage (``model_not_configured``). It references ``model_connections`` with RESTRICT, so a connection a scan used
cannot be deleted out from under the record; revoking a connection sets its status and leaves the row.

The column is indexed: it is a foreign key, and every foreign key in this schema is indexed (Blueprint 03).
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE review_runs ADD COLUMN model_connection_id UUID, "
        "ADD CONSTRAINT fk_review_runs_model_connection_id_model_connections "
        "FOREIGN KEY(model_connection_id) REFERENCES model_connections (id) ON DELETE RESTRICT"
    )
    op.execute("CREATE INDEX ix_review_runs_model_connection_id ON review_runs (model_connection_id)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_review_runs_model_connection_id")
    op.execute("ALTER TABLE review_runs DROP CONSTRAINT fk_review_runs_model_connection_id_model_connections")
    op.execute("ALTER TABLE review_runs DROP COLUMN model_connection_id")
