"""An imported observation and a declared link get their own tables, and two kind vocabularies widen.

Phase 3's intake items need somewhere to put what the owner declares. `imported_observations` is not a row of
`observations` behind a flag (ADR-056): it has a source, a capture time and an environment, nothing ran to produce it, and
it has no run or scope to key on. `artifact_links` is the owner's statement that one artifact version describes another,
with the verdict of the last check on it; re-verification replaces the row's state rather than appending a second row.

Two CHECK constraints widen: `assets.kind` gains `policy` (P6.1) and `artifacts.kind` gains `openapi` (E1.2) and `policy`.
Nothing is backfilled: every existing row keeps a kind the new checks allow.

The downgrade puts the old checks back and drops the two tables. A database that holds a `policy` asset or an `openapi`
artifact refuses that first step, and the refusal is the honest answer: the alternative is deleting somebody's row to make
a schema change go through. The rollback check runs on an empty database, where there is nothing to refuse.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# This revision must recreate the contract as it stood at 0046, even after later formats ship.
EXPORT_FORMATS = ("json", "pdf", "sarif")

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

ASSET_KINDS = ("source", "url", "openapi", "policy")
ARTIFACT_KINDS = ("zip", "github", "openapi", "policy")
LINK_STATE_VALUES = ("verified", "unverified", "mismatch")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(repr(value) for value in values)


def upgrade() -> None:
    op.create_table(
        "imported_observations",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("asset_id", sa.UUID(), nullable=False),
        sa.Column("artifact_version_id", sa.UUID(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("environment", sa.Text(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("content_digest", sa.Text(), nullable=False),
        sa.Column("content_digest_serialization", sa.Text(), nullable=False),
        sa.Column("content_bytes", sa.BigInteger(), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_imported_observations"),
        sa.UniqueConstraint("project_id", "id", name="uq_imported_observations_project_id_id"),
        # The same export imported twice is a conflict, not a second row (H-1, 21 December 2026).
        sa.UniqueConstraint("project_id", "asset_id", "source", "captured_at",
                            name="uq_imported_observations_project_asset_source_captured_at"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                name="fk_imported_observations_project_id_projects", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id", "asset_id"], ["assets.project_id", "assets.id"],
                                name="fk_imported_observations_project_id_asset_id_assets", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id", "artifact_version_id"],
                                ["artifact_versions.project_id", "artifact_versions.id"],
                                name="fk_imported_observations_project_id_artifact_version_id_artifac",
                                ondelete="RESTRICT"),
        sa.CheckConstraint("content_digest ~ '^[0-9a-f]{64}$'", name="digest_sha256"),
        sa.CheckConstraint("content_digest_serialization IN ('jcs-rfc8785-v1')", name="content_digest_serialization"),
        sa.CheckConstraint("length(btrim(source)) BETWEEN 1 AND 200", name="source_len"),
        sa.CheckConstraint("length(btrim(environment)) BETWEEN 1 AND 100", name="environment_len"),
        sa.CheckConstraint("content_bytes BETWEEN 1 AND 16777216", name="content_bytes_range"),
        sa.CheckConstraint("record_count BETWEEN 0 AND 10000", name="record_count_range"),
    )
    # (project_id, asset_id) is the first half of the unique key below, so an index on it alone adds nothing.
    op.create_index("ix_imported_observations_project_id_artifact_version_id", "imported_observations",
                    ["project_id", "artifact_version_id"])

    op.create_table(
        "artifact_links",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("left_artifact_version_id", sa.UUID(), nullable=False),
        sa.Column("right_artifact_version_id", sa.UUID(), nullable=False),
        sa.Column("left_digest", sa.Text(), nullable=False),
        sa.Column("right_digest", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), server_default="'references'", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_artifact_links"),
        sa.UniqueConstraint("project_id", "id", name="uq_artifact_links_project_id_id"),
        # Re-verification replaces the row's state, so one ordered pair is one row.
        sa.UniqueConstraint("project_id", "left_artifact_version_id", "right_artifact_version_id",
                            name="uq_artifact_links_project_left_right"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                name="fk_artifact_links_project_id_projects", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id", "left_artifact_version_id"],
                                ["artifact_versions.project_id", "artifact_versions.id"],
                                name="fk_artifact_links_project_id_left_artifact_version_id_artifact_",
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id", "right_artifact_version_id"],
                                ["artifact_versions.project_id", "artifact_versions.id"],
                                name="fk_artifact_links_project_id_right_artifact_version_id_artifact",
                                ondelete="RESTRICT"),
        sa.CheckConstraint(f"state IN ({_in(LINK_STATE_VALUES)})", name="state"),
        sa.CheckConstraint("relation IN ('references')", name="relation"),
        sa.CheckConstraint("left_artifact_version_id <> right_artifact_version_id", name="ends_differ"),
        sa.CheckConstraint("left_digest ~ '^[0-9a-f]{64}$'", name="left_digest_sha256"),
        sa.CheckConstraint("right_digest ~ '^[0-9a-f]{64}$'", name="right_digest_sha256"),
        sa.CheckConstraint("(state = 'verified' AND reason IS NULL) OR "
                           "(state <> 'verified' AND length(btrim(reason)) > 0)", name="reason_when_unverified"),
    )
    # (project_id, left_artifact_version_id) is the first half of the unique pair, so it needs no index of its own.
    op.create_index("ix_artifact_links_project_id_right_artifact_version_id", "artifact_links",
                    ["project_id", "right_artifact_version_id"])

    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_kind")
    op.execute(f"ALTER TABLE assets ADD CONSTRAINT ck_assets_kind CHECK (kind IN ({_in(ASSET_KINDS)}))")
    op.execute("ALTER TABLE artifacts DROP CONSTRAINT ck_artifacts_kind")
    op.execute(f"ALTER TABLE artifacts ADD CONSTRAINT ck_artifacts_kind CHECK (kind IN ({_in(ARTIFACT_KINDS)}))")
    # An export can be recorded in the SARIF form the phase 3 export item serves (S1.1/S1.2). It widens here rather than
    # in a migration of its own so that item never waits on a schema change.
    op.execute("ALTER TABLE exports DROP CONSTRAINT ck_exports_format")
    op.execute(f"ALTER TABLE exports ADD CONSTRAINT ck_exports_format CHECK (format IN ({_in(EXPORT_FORMATS)}))")


def downgrade() -> None:
    """Put the two narrow checks back, then drop the tables.

    The checks come first on purpose: a database holding a `policy` asset, an `openapi` artifact or a recorded `sarif`
    export refuses here, while the two tables still exist, rather than after they are gone. That refusal is the honest
    answer - the alternative is deleting somebody's row - and the rollback check runs on an empty database, where there is
    nothing to refuse.
    """
    # A link between two existing ZIP versions can pass every old check. Lock both tables until the
    # end of the transaction so a concurrent import cannot land between preflight and DROP TABLE.
    op.execute("LOCK TABLE artifact_links, imported_observations IN ACCESS EXCLUSIVE MODE")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM artifact_links) OR EXISTS (SELECT 1 FROM imported_observations) THEN "
        "RAISE EXCEPTION '0046 rollback would discard artifact links or imported observations'; "
        "END IF; END $$;"
    )
    op.execute("ALTER TABLE exports DROP CONSTRAINT ck_exports_format")
    op.execute("ALTER TABLE exports ADD CONSTRAINT ck_exports_format CHECK (format IN ('json', 'pdf'))")
    op.execute("ALTER TABLE artifacts DROP CONSTRAINT ck_artifacts_kind")
    op.execute("ALTER TABLE artifacts ADD CONSTRAINT ck_artifacts_kind CHECK (kind IN ('zip', 'github'))")
    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_kind")
    op.execute("ALTER TABLE assets ADD CONSTRAINT ck_assets_kind CHECK (kind IN ('source', 'url', 'openapi'))")
    op.drop_index("ix_artifact_links_project_id_right_artifact_version_id", table_name="artifact_links")
    op.drop_table("artifact_links")
    op.drop_index("ix_imported_observations_project_id_artifact_version_id", table_name="imported_observations")
    op.drop_table("imported_observations")
