"""A session can hold one install attempt while the browser is at GitHub.

The install flow leaves the API and comes back through GitHub, so something has to connect the return to the session
that started it. That something is a random state, and only its hash is kept, on the session row: the callback compares
what GitHub returned against it, a state issued to one session is refused for another, and the row is cleared when the
callback arrives so a replayed one registers nothing.

``github_install_project_id`` is where the browser goes back to, and it is a bare id rather than a foreign key: it
lives for the ten minutes of one flow, and a project deleted in that window should not fail the callback with a
constraint error, it should send the browser to the project list.
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN github_install_state_hash TEXT")
    op.execute("ALTER TABLE sessions ADD COLUMN github_install_project_id UUID")
    op.execute("ALTER TABLE sessions ADD COLUMN github_install_started_at TIMESTAMP WITH TIME ZONE")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN github_install_started_at")
    op.execute("ALTER TABLE sessions DROP COLUMN github_install_project_id")
    op.execute("ALTER TABLE sessions DROP COLUMN github_install_state_hash")
