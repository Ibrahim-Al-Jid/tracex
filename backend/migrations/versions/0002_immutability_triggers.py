"""Append-only / immutable tables are enforced by the database, not only by services.

Revision ID: 0002
Revises: 0001

Blueprint 03: artifact versions, manifests, evidence, validation decisions, reports, audit and
security events are immutable or append-only. A trigger rejects UPDATE and DELETE on them.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = (
    "artifact_versions", "run_manifests", "evidence", "validation_decisions", "reports",
    "audit_events", "security_events", "model_usage", "finding_evidence", "evidence_links",
    "candidate_evidence", "scope_artifacts",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION tracex_forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'table % is immutable (% rejected)', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$
        """
    )
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()"
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
    op.execute("DROP FUNCTION IF EXISTS tracex_forbid_mutation()")
