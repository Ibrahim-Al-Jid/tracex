"""Append-only verification history for model connections."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_connection_verification_history",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("model_connection_id", pg.UUID(as_uuid=True),
                  sa.ForeignKey("model_connections.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("error_code", sa.Text, nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("attempt_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_model_connection_verification_history_conn_id",
        "model_connection_verification_history",
        ["model_connection_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_model_connection_verification_history_conn_id",
        table_name="model_connection_verification_history",
    )
    op.drop_table("model_connection_verification_history")
