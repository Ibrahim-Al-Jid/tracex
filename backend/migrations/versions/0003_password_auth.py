"""Email and password sign-in replaces OIDC identity (ADR-015).

Revision ID: 0003
Revises: 0002

accounts loses issuer/subject and gains email, password_hash, failed_login_count and locked_until.
Rows that exist before this revision get a placeholder email and no password: they cannot sign in until a
password reset sets one. password_reset_tokens stores only token hashes.
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE accounts ADD COLUMN email TEXT")
    op.execute("UPDATE accounts SET email = lower('migrated-' || id::text || '@invalid.invalid')")
    op.execute("ALTER TABLE accounts ALTER COLUMN email SET NOT NULL")
    op.execute("ALTER TABLE accounts ADD COLUMN password_hash TEXT")
    op.execute("ALTER TABLE accounts ADD COLUMN failed_login_count INTEGER DEFAULT 0 NOT NULL")
    op.execute("ALTER TABLE accounts ADD COLUMN locked_until TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE accounts DROP CONSTRAINT uq_accounts_issuer_subject")
    op.execute("ALTER TABLE accounts DROP COLUMN issuer")
    op.execute("ALTER TABLE accounts DROP COLUMN subject")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT uq_accounts_email UNIQUE (email)")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT ck_accounts_email_normalised "
               "CHECK (email = lower(btrim(email)) AND length(email) BETWEEN 3 AND 254)")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT ck_accounts_failed_login_count_nonnegative CHECK (failed_login_count >= 0)")
    op.execute(
        "CREATE TABLE password_reset_tokens ( id UUID DEFAULT gen_random_uuid() NOT NULL, account_id UUID NOT NULL, "
        "token_hash TEXT NOT NULL, expires_at TIMESTAMP WITH TIME ZONE NOT NULL, used_at TIMESTAMP WITH TIME ZONE, "
        "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, CONSTRAINT pk_password_reset_tokens PRIMARY KEY (id), "
        "CONSTRAINT fk_password_reset_tokens_account_id_accounts FOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE RESTRICT, "
        "CONSTRAINT uq_password_reset_tokens_token_hash UNIQUE (token_hash) )"
    )
    op.execute("CREATE INDEX ix_password_reset_tokens_account_id ON password_reset_tokens (account_id)")


def downgrade() -> None:
    op.execute("DROP TABLE password_reset_tokens")
    op.execute("ALTER TABLE accounts DROP CONSTRAINT ck_accounts_failed_login_count_nonnegative")
    op.execute("ALTER TABLE accounts DROP CONSTRAINT ck_accounts_email_normalised")
    op.execute("ALTER TABLE accounts DROP CONSTRAINT uq_accounts_email")
    op.execute("ALTER TABLE accounts ADD COLUMN issuer TEXT")
    op.execute("ALTER TABLE accounts ADD COLUMN subject TEXT")
    op.execute("UPDATE accounts SET issuer = 'password-auth', subject = id::text")
    op.execute("ALTER TABLE accounts ALTER COLUMN issuer SET NOT NULL")
    op.execute("ALTER TABLE accounts ALTER COLUMN subject SET NOT NULL")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT uq_accounts_issuer_subject UNIQUE (issuer, subject)")
    for col in ("locked_until", "failed_login_count", "password_hash", "email"):
        op.execute(f"ALTER TABLE accounts DROP COLUMN {col}")
