"""Idempotency-Key records for every side-effect mutation (ADR-026).

Revision ID: 0004
Revises: 0003

Blueprint 03 (REST interface baseline): all mutations with side effects use Idempotency-Key and payload
digest, and reuse with a different payload returns 409. The record holds the digest of the first request and
the response it produced, so a retry replays that response instead of writing twice.

``scope_id`` is the project for project-scoped actions and the account for account-scoped ones (model
connections). It exists so the unique constraint can be a plain one: a nullable ``project_id`` in the key
would let duplicates through, because PostgreSQL treats NULLs as distinct.
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE idempotency_records ( id UUID DEFAULT gen_random_uuid() NOT NULL, account_id UUID NOT NULL, "
        "project_id UUID, scope_id UUID NOT NULL, action TEXT NOT NULL, idempotency_key TEXT NOT NULL, "
        "request_digest TEXT NOT NULL, status_code INTEGER NOT NULL, response_body JSONB NOT NULL, "
        "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
        "CONSTRAINT pk_idempotency_records PRIMARY KEY (id), "
        "CONSTRAINT uq_idempotency_records_scope_key UNIQUE (account_id, action, scope_id, idempotency_key), "
        "CONSTRAINT fk_idempotency_records_account_id_accounts FOREIGN KEY(account_id) REFERENCES accounts (id) "
        "ON DELETE RESTRICT, "
        "CONSTRAINT fk_idempotency_records_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) "
        "ON DELETE RESTRICT, "
        "CONSTRAINT ck_idempotency_records_key_len CHECK (length(idempotency_key) BETWEEN 8 AND 128), "
        "CONSTRAINT ck_idempotency_records_action_len CHECK (length(action) BETWEEN 1 AND 64), "
        "CONSTRAINT ck_idempotency_records_digest_sha256 CHECK (request_digest ~ '^[0-9a-f]{64}$'), "
        "CONSTRAINT ck_idempotency_records_status_range CHECK (status_code BETWEEN 100 AND 599) )"
    )
    op.execute("CREATE INDEX ix_idempotency_records_project_id ON idempotency_records (project_id)")


def downgrade() -> None:
    op.execute("DROP TABLE idempotency_records")
