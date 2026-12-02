"""Project purge and stored-byte reuse.

Revision ID: 0005
Revises: 0004

Four schema changes, each with its decision record:

* audit_events and security_events keep their rows when a project is purged: the project reference is
  cleared (ON DELETE SET NULL) instead of blocking the delete, because the audit trail has to outlive the
  data it describes (ADR-027).
* tracex_forbid_mutation still rejects every UPDATE, and rejects every DELETE except a delete inside a
  transaction that sets ``tracex.purge_project`` to the row's own project id. The purge job is the only
  caller, and the setting is transaction-local (ADR-027).
* artifact_versions is unique per artifact instead of per project, so two artifacts in one project can
  reference the same immutable object version when the bytes are identical (ADR-028).
* upload_intents gains reuse_object_key and reuse_object_version: an upload whose digest is already
  stored in the project records where the bytes already are instead of writing them a second time
  (ADR-028).
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

FORBID_EVERYTHING = """
CREATE OR REPLACE FUNCTION tracex_forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'table % is immutable (% rejected)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$
"""

FORBID_EXCEPT_PURGE = """
CREATE OR REPLACE FUNCTION tracex_forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    purge_target text := coalesce(current_setting('tracex.purge_project', true), '');
    old_project text := to_jsonb(OLD) ->> 'project_id';
BEGIN
    IF purge_target <> '' AND old_project = purge_target THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        -- The one UPDATE a purge causes: the foreign key clearing a project reference. Nothing else changes.
        IF (to_jsonb(OLD) - 'project_id') = (to_jsonb(NEW) - 'project_id')
           AND (to_jsonb(NEW) ->> 'project_id') IS NULL THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'table % is immutable (% rejected)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$
"""


def upgrade() -> None:
    for table in ("audit_events", "security_events"):
        constraint = f"fk_{table}_project_id_projects"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {constraint}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
            "FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE SET NULL"
        )
    op.execute(FORBID_EXCEPT_PURGE)
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT uq_artifact_versions_project_id_object_key_object_version")
    # The new unique key covers (project_id, artifact_id), so the index 0001 created for that foreign key is redundant.
    op.execute("DROP INDEX IF EXISTS ix_artifact_versions_project_id_artifact_id")
    op.execute(
        "ALTER TABLE artifact_versions ADD CONSTRAINT uq_artifact_versions_project_artifact_object_version "
        "UNIQUE (project_id, artifact_id, object_key, object_version)"
    )
    op.execute("ALTER TABLE upload_intents ADD COLUMN reuse_object_key TEXT")
    op.execute("ALTER TABLE upload_intents ADD COLUMN reuse_object_version TEXT")
    op.execute(
        "ALTER TABLE upload_intents ADD CONSTRAINT ck_upload_intents_reuse_pair "
        "CHECK ((reuse_object_key IS NULL) = (reuse_object_version IS NULL))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE upload_intents DROP CONSTRAINT ck_upload_intents_reuse_pair")
    op.execute("ALTER TABLE upload_intents DROP COLUMN reuse_object_version")
    op.execute("ALTER TABLE upload_intents DROP COLUMN reuse_object_key")
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT uq_artifact_versions_project_artifact_object_version")
    op.execute(
        "ALTER TABLE artifact_versions ADD CONSTRAINT uq_artifact_versions_project_id_object_key_object_version "
        "UNIQUE (project_id, object_key, object_version)"
    )
    op.execute("CREATE INDEX ix_artifact_versions_project_id_artifact_id ON artifact_versions (project_id, artifact_id)")
    op.execute(FORBID_EVERYTHING)
    for table in ("audit_events", "security_events"):
        constraint = f"fk_{table}_project_id_projects"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {constraint}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
            "FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT"
        )
