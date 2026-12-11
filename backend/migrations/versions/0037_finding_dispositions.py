"""A finding can be dispositioned: false positive, accepted risk, fixed, or open again.

The only lever on a finding was an override of its priority, and the one state it could hold was `open`. "We fixed it"
and "the detector stopped seeing it" therefore read the same, and the same noise came back every review with no way to
say it had been judged. `finding_dispositions` is the owner's decision, append-only so every change keeps its actor, its
reason and its time; the newest row is the one in force.

Accepted risk carries an optional expiry, and an accepted risk whose expiry has passed reads as open without anyone
writing a row for it. A finding marked fixed that a later run observes again is recorded as `regressed` - the run's row,
not the owner's - so the reopening is visible rather than silent.

`findings.remediation_state` goes: it held `open` and nothing read it, and the current state is now the newest row.
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finding_dispositions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("cause", sa.Text(), server_default="'owner'", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        # The order decisions are read in. Two rows written in one transaction share created_at, so the newest row has
        # to be named by something that only moves forward.
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_finding_dispositions"),
        sa.UniqueConstraint("project_id", "id", name="uq_finding_dispositions_project_id_id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_finding_dispositions_project_id_projects",
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id", "finding_id"], ["findings.project_id", "findings.id"],
                                name="fk_finding_dispositions_project_id_finding_id_findings", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["actor_id"], ["accounts.id"], name="fk_finding_dispositions_actor_id_accounts",
                                ondelete="RESTRICT"),
        # The names carry no prefix: the metadata's naming convention adds `ck_<table>_` to each.
        sa.CheckConstraint("state IN ('open', 'false_positive', 'accepted_risk', 'fixed')",
                           name="state"),
        sa.CheckConstraint("cause IN ('owner', 'regressed')", name="cause"),
        sa.CheckConstraint("length(reason) BETWEEN 3 AND 500", name="reason_len"),
        sa.CheckConstraint("expires_at IS NULL OR state = 'accepted_risk'",
                           name="expiry_only_for_accepted_risk"),
    )
    op.create_index("ix_finding_dispositions_project_id_finding_id", "finding_dispositions",
                    ["project_id", "finding_id"])
    op.create_index("ix_finding_dispositions_actor_id", "finding_dispositions", ["actor_id"])
    op.execute("CREATE TRIGGER trg_finding_dispositions_immutable BEFORE UPDATE OR DELETE ON finding_dispositions "
               "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()")
    op.drop_column("findings", "remediation_state")
    # `updated_at` existed because the finding carried a mutable column. It carries none now, and nothing updates a
    # finding row: the state is the newest disposition.
    op.drop_column("findings", "updated_at")


def downgrade() -> None:
    op.add_column("findings", sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                                        nullable=False))
    op.add_column("findings", sa.Column("remediation_state", sa.Text(), server_default="'open'", nullable=False))
    op.execute("ALTER TABLE findings ADD CONSTRAINT ck_findings_remediation_state "
               "CHECK (remediation_state IN ('open'))")
    op.execute("DROP TRIGGER IF EXISTS trg_finding_dispositions_immutable ON finding_dispositions")
    op.drop_table("finding_dispositions")
