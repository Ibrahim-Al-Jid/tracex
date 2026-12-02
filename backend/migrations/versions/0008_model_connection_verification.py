"""Persist credential verification results and fence concurrent attempts."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE model_connections DROP CONSTRAINT ck_model_connections_status, "
        "ADD COLUMN verification_attempt_id UUID, "
        "ADD COLUMN verification_deadline TIMESTAMP WITH TIME ZONE, "
        "ADD COLUMN verified_at TIMESTAMP WITH TIME ZONE, "
        "ADD COLUMN verification_error_code TEXT, "
        "ADD COLUMN verification_duration_ms INTEGER, "
        "ADD COLUMN revoked_at TIMESTAMP WITH TIME ZONE, "
        "ADD CONSTRAINT ck_model_connections_status CHECK (status IN ('pending_verification', 'verifying', 'ready', "
        "'invalid', 'revoked', 'rate_limited', 'unavailable', 'timeout', 'malformed_response', 'error')), "
        "ADD CONSTRAINT ck_model_connections_verification_claim CHECK ("
        "(status = 'verifying') = (verification_attempt_id IS NOT NULL) AND "
        "(status = 'verifying') = (verification_deadline IS NOT NULL)), "
        "ADD CONSTRAINT ck_model_connections_verification_duration CHECK (verification_duration_ms >= 0), "
        "ADD CONSTRAINT ck_model_connections_revocation CHECK (revoked_at IS NULL OR status = 'revoked')"
    )
    # Before D2 only user-revoked connections could have this state.
    op.execute("UPDATE model_connections SET revoked_at=updated_at WHERE status='revoked'")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE model_connections DROP CONSTRAINT ck_model_connections_status, "
        "DROP CONSTRAINT ck_model_connections_verification_claim, "
        "DROP CONSTRAINT ck_model_connections_verification_duration, "
        "DROP CONSTRAINT ck_model_connections_revocation"
    )
    op.execute(
        "UPDATE model_connections SET status=CASE WHEN status='verifying' THEN 'pending_verification' ELSE 'unavailable' END "
        "WHERE status NOT IN ('pending_verification', 'ready', 'unavailable', 'revoked') OR "
        "(status='revoked' AND revoked_at IS NULL)"
    )
    op.execute(
        "ALTER TABLE model_connections DROP COLUMN verification_attempt_id, DROP COLUMN verification_deadline, "
        "DROP COLUMN verified_at, DROP COLUMN verification_error_code, DROP COLUMN verification_duration_ms, DROP COLUMN revoked_at, "
        "ADD CONSTRAINT ck_model_connections_status CHECK (status IN ('pending_verification', 'ready', 'unavailable', 'revoked'))"
    )
