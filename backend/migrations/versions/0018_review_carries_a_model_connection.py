"""A review can name the model connection it was started with.

``reviews.model_connection_id`` is null for a review that uses rules only, which is every review before this
revision. When it is set, the worker builds the specialist seam from that connection, so the running application
dispatches the model units the seams accept. The connection is checked to belong to the requesting account and to be
ready when the scan is created; the worker does not trust that check and the gateway refuses a connection that has
since been revoked or rotated. The foreign key restricts deletion: a connection is revoked (kept, with its state),
never deleted.
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE reviews ADD COLUMN model_connection_id UUID")
    op.execute("ALTER TABLE reviews ADD CONSTRAINT fk_reviews_model_connection_id_model_connections "
               "FOREIGN KEY(model_connection_id) REFERENCES model_connections (id) ON DELETE RESTRICT")
    op.execute("CREATE INDEX ix_reviews_model_connection_id ON reviews (model_connection_id)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_reviews_model_connection_id")
    op.execute("ALTER TABLE reviews DROP CONSTRAINT fk_reviews_model_connection_id_model_connections")
    op.execute("ALTER TABLE reviews DROP COLUMN model_connection_id")
