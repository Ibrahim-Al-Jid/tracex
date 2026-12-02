"""Shared rate limit buckets (ADR-016, R1.1).

Revision ID: 0006
Revises: 0005

The token buckets used to live in the memory of one API process, so a second worker or instance would each admit
the full burst. The counters now live in PostgreSQL, which every process already uses: one row per (action,
bucket key), updated by a single atomic statement. The table is UNLOGGED: it skips the write-ahead log, which
makes each check cheaper, and a crash empties it, which only means every bucket starts full again. Nothing here
is evidence or customer data, so losing it loses nothing that has to be kept.
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE UNLOGGED TABLE rate_limit_buckets ( action TEXT NOT NULL, bucket_key TEXT NOT NULL, "
        "tokens DOUBLE PRECISION NOT NULL, refilled_at TIMESTAMP WITH TIME ZONE NOT NULL, "
        "CONSTRAINT pk_rate_limit_buckets PRIMARY KEY (action, bucket_key), "
        "CONSTRAINT ck_rate_limit_buckets_action_len CHECK (length(action) BETWEEN 1 AND 64), "
        "CONSTRAINT ck_rate_limit_buckets_key_len CHECK (length(bucket_key) BETWEEN 1 AND 128), "
        "CONSTRAINT ck_rate_limit_buckets_tokens_nonneg CHECK (tokens >= 0) )"
    )
    op.execute("CREATE INDEX ix_rate_limit_buckets_refilled_at ON rate_limit_buckets (refilled_at)")


def downgrade() -> None:
    op.execute("DROP TABLE rate_limit_buckets")
