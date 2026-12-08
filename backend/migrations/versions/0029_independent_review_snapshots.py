"""Allow independent snapshots for reviews of the same artifact version."""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

_DIGEST_KEY = "uq_source_snapshots_project_id_artifact_version_id_norm_aca6"
_INVENTORY_INDEX = "ix_source_snapshots_artifact_latest"
# Dropping the unique constraint above dropped the only index that covered the (project_id, artifact_version_id)
# foreign key, and schema.py generates one per uncovered foreign key, so the migration creates it under that name.
_FK_INDEX = "ix_source_snapshots_project_id_artifact_version_id"


def upgrade() -> None:
    op.drop_constraint(_DIGEST_KEY, "source_snapshots", type_="unique")
    op.create_index(_FK_INDEX, "source_snapshots", ["project_id", "artifact_version_id"])
    op.create_index(_INVENTORY_INDEX, "source_snapshots", ["project_id", "artifact_version_id", "created_at", "id"])


def downgrade() -> None:
    # PostgreSQL refuses this if repeat reviews have published snapshots. Existing history stays intact.
    op.create_unique_constraint(_DIGEST_KEY, "source_snapshots", ["project_id", "artifact_version_id", "normalized_digest"])
    op.drop_index(_INVENTORY_INDEX, table_name="source_snapshots")
    op.drop_index(_FK_INDEX, table_name="source_snapshots")
