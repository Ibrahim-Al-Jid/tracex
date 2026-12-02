"""Owner overrides of finding priority (R1.2 C5, risk-policy-2).

Revision ID: 0007
Revises: 0006

Append-only: setting, changing and removing an override are each a new row, the newest row wins and a NULL priority
means the override was removed. The reason is required. The write path (`modules/risk/overrides.py`) checks the owner
role and audits; the table only keeps the history.
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE finding_overrides ( id UUID DEFAULT gen_random_uuid() NOT NULL, project_id UUID NOT NULL, "
        "finding_id UUID NOT NULL, priority TEXT, reason TEXT NOT NULL, actor_id UUID NOT NULL, "
        "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
        "CONSTRAINT pk_finding_overrides PRIMARY KEY (id), "
        "CONSTRAINT uq_finding_overrides_project_id_id UNIQUE (project_id, id), "
        "CONSTRAINT fk_finding_overrides_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE RESTRICT, "
        "CONSTRAINT fk_finding_overrides_actor_id_accounts FOREIGN KEY(actor_id) REFERENCES accounts (id) ON DELETE RESTRICT, "
        "CONSTRAINT fk_finding_overrides_project_id_finding_id_findings FOREIGN KEY(project_id, finding_id) "
        "REFERENCES findings (project_id, id) ON DELETE RESTRICT, "
        "CONSTRAINT ck_finding_overrides_priority CHECK (priority IS NULL OR priority IN ('P0', 'P1', 'P2', 'P3', 'excluded')), "
        "CONSTRAINT ck_finding_overrides_reason_len CHECK (length(reason) BETWEEN 3 AND 500) )"
    )
    op.execute("CREATE INDEX ix_finding_overrides_project_id_finding_id ON finding_overrides (project_id, finding_id)")
    op.execute("CREATE INDEX ix_finding_overrides_actor_id ON finding_overrides (actor_id)")
    # Append-only is enforced, not just intended: the same function 0002 installed, which the purge job may bypass only
    # for the project it is purging (0005), so the history cannot be edited or dropped by any other path.
    op.execute(
        "CREATE TRIGGER trg_finding_overrides_immutable BEFORE UPDATE OR DELETE ON finding_overrides "
        "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE finding_overrides")
