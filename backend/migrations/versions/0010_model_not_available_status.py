"""Add the model_not_available verification status.

A valid credential that cannot reach the catalogue model (403/404 from the provider's model
lookup) is not a bad key and must not be reported as one.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_STATUSES = (
    "'pending_verification', 'verifying', 'ready', 'invalid', 'revoked', 'rate_limited', 'unavailable', "
    "'timeout', 'malformed_response', 'model_not_available', 'error'"
)
_PREVIOUS_STATUSES = (
    "'pending_verification', 'verifying', 'ready', 'invalid', 'revoked', 'rate_limited', 'unavailable', "
    "'timeout', 'malformed_response', 'error'"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE model_connections DROP CONSTRAINT ck_model_connections_status, "
        f"ADD CONSTRAINT ck_model_connections_status CHECK (status IN ({_STATUSES}))"
    )


def downgrade() -> None:
    op.execute("UPDATE model_connections SET status='error' WHERE status='model_not_available'")
    op.execute(
        "ALTER TABLE model_connections DROP CONSTRAINT ck_model_connections_status, "
        f"ADD CONSTRAINT ck_model_connections_status CHECK (status IN ({_PREVIOUS_STATUSES}))"
    )
