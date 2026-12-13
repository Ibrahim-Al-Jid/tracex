"""A username has the shape the service accepts, and the database says so too."""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

_NAME = "ck_accounts_username_shape"
# Before applying this to a real database, count the rows that would fail it, because VALIDATE stops on the first one:
#   SELECT count(*) FROM accounts WHERE username IS NOT NULL AND username !~ '^[a-z0-9][a-z0-9_.-]{2,31}$'

# The same rule as identity.service.normalise_username: lowercase, 3 to 32 characters, starting with a letter or digit.
_RULE = "username IS NULL OR username ~ '^[a-z0-9][a-z0-9_.-]{2,31}$'"


def upgrade() -> None:
    # NOT VALID takes the lock only for the catalogue change; VALIDATE then scans the table under a lock that lets
    # reads and writes continue. A row that breaks the rule fails the migration: no username is edited here.
    op.execute(f"ALTER TABLE accounts ADD CONSTRAINT {_NAME} CHECK ({_RULE}) NOT VALID")
    op.execute(f"ALTER TABLE accounts VALIDATE CONSTRAINT {_NAME}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE accounts DROP CONSTRAINT {_NAME}")
