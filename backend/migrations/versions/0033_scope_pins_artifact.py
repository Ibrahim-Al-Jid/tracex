"""A scope records the artifact version its review was created against.

`scope_artifacts` was declared for this and never written, so a queued review analysed whatever artifact version was
newest when a worker claimed it. The write is in `modules/reviews/service.py:create` from here on; this revision fills
the row for the reviews that were queued before it, using the version the worker would have picked for them, so an
in-flight review keeps the behaviour it was created under instead of failing on a missing pin.

The backfill is bounded to scopes that have no source row. A scope that already has one was written by the new code and
is left alone, which also makes the revision safe to re-run against a database that has been serving traffic.
"""

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

_BACKFILL = """
INSERT INTO scope_artifacts(project_id, run_id, scope_id, artifact_version_id, role)
SELECT s.project_id, s.run_id, s.id, av.id, 'source'
FROM run_scopes s
JOIN LATERAL (
    SELECT av.id
    FROM artifacts a
    JOIN artifact_versions av ON av.artifact_id = a.id AND av.project_id = a.project_id
    WHERE a.asset_id = s.asset_id AND a.project_id = s.project_id
    ORDER BY av.created_at DESC, av.id DESC
    LIMIT 1
) av ON true
WHERE NOT EXISTS (
    SELECT 1 FROM scope_artifacts sa
    WHERE sa.scope_id = s.id AND sa.project_id = s.project_id AND sa.role = 'source'
)
"""


def upgrade() -> None:
    op.execute(_BACKFILL)


def downgrade() -> None:
    # The rows this revision wrote are indistinguishable from the ones the service writes, and dropping them would
    # unpin reviews that are still queued. Nothing to undo.
    pass
