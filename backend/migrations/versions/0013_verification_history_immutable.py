"""Enforce the append-only verification history the schema and migration 0009 already describe.

``model_connection_verification_history`` is called append-only in the schema comment and in migration
0009, but it was never added to the immutability triggers from migration 0002, so nothing enforced it.
This adds the same trigger the other immutable tables carry.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TRIGGER trg_model_connection_verification_history_immutable "
        "BEFORE UPDATE OR DELETE ON model_connection_verification_history "
        "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()"
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_model_connection_verification_history_immutable "
        "ON model_connection_verification_history"
    )
