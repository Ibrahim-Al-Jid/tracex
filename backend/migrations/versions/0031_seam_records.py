"""The seam's two records, filled, and the coverage table it writes (phase 5, step 0.1).

An observation is what an engine said; a finding is what TraceX asserts. Both records existed, but neither could say
everything the seam needs: an observation could not name the check it belongs to, the version of the rule that produced
it, the identity a dependency advisory or a secret carries, or prove the payload it rested on; a finding could not say
which CWE it named, which severity it declared or what remediation it offered; an occurrence could not carry the typed
evidence array its assertion rests on. This adds exactly those, plus one table.

No data rewrite. Every column is nullable, and a null is a real state rather than a gap: a row written before this
migration has no check id because the check was resolved from the rule at read time, and the registry still resolves it
that way for those rows.

What is deliberately *not* added:

* the tool id and version on ``observations``: they are on ``tool_runs``, which the row already points at, and a copy
  would be a second answer to the same question;
* the validation state on ``findings``: a finding is re-asserted by every scan and its state belongs to that run's
  occurrence, where ``finding_occurrences.validation_state`` already holds it;
* the assessed severity on ``findings``: that is ``risk_assessments.severity``, computed per run from the asset
  declaration. The column added here is the severity the weakness record *declared*, which is a different fact.

``coverage_rows`` is the one new table: one row per capability per target per run, with four states and a reason code.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("observations", sa.Column("capability_id", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("rule_version", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("identity", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("payload_digest", sa.Text(), nullable=True))
    op.execute("ALTER TABLE observations ADD CONSTRAINT ck_observations_payload_digest_sha256 "
               "CHECK (payload_digest IS NULL OR payload_digest ~ '^[0-9a-f]{64}$')")

    op.add_column("findings", sa.Column("cwe_id", sa.Text(), nullable=True))
    op.add_column("findings", sa.Column("severity", sa.Text(), nullable=True))
    op.add_column("findings", sa.Column("remediation", sa.Text(), nullable=True))
    op.execute("ALTER TABLE findings ADD CONSTRAINT ck_findings_severity "
               "CHECK (severity IS NULL OR severity IN ('none', 'low', 'medium', 'high', 'critical'))")
    op.execute("ALTER TABLE findings ADD CONSTRAINT ck_findings_cwe_id_shape "
               "CHECK (cwe_id IS NULL OR cwe_id ~ '^CWE-[0-9]{1,5}$')")

    op.add_column("finding_occurrences", sa.Column("observations", pg.JSONB(), nullable=True))
    op.execute("ALTER TABLE finding_occurrences ADD CONSTRAINT ck_finding_occurrences_observations_is_array "
               "CHECK (observations IS NULL OR jsonb_typeof(observations) = 'array')")

    op.create_table(
        "coverage_rows",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("scope_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("capability_id", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("tool_id", sa.Text(), nullable=True),
        sa.Column("tool_version", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "id", name="uq_coverage_rows_project_id_id"),
        sa.UniqueConstraint("project_id", "run_id", "id", name="uq_coverage_rows_project_id_run_id_id"),
        sa.UniqueConstraint("run_id", "scope_id", "capability_id", "target",
                            name="uq_coverage_rows_run_id_scope_id_capability_id_target"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT",
                                name="fk_coverage_rows_project_id_projects"),
        sa.ForeignKeyConstraint(["project_id", "run_id"], ["review_runs.project_id", "review_runs.id"],
                                ondelete="RESTRICT", name="fk_coverage_rows_project_id_run_id_review_runs"),
        sa.ForeignKeyConstraint(["project_id", "run_id", "scope_id"],
                                ["run_scopes.project_id", "run_scopes.run_id", "run_scopes.id"],
                                ondelete="RESTRICT", name="fk_coverage_rows_project_id_run_id_scope_id_run_scopes"),
    )
    op.create_index("ix_coverage_rows_project_id_run_id_scope_id", "coverage_rows",
                    ["project_id", "run_id", "scope_id"])
    op.execute("ALTER TABLE coverage_rows ADD CONSTRAINT ck_coverage_rows_state "
               "CHECK (state IN ('executed', 'failed', 'skipped', 'not_applicable'))")
    op.execute("ALTER TABLE coverage_rows ADD CONSTRAINT ck_coverage_rows_reason_matches_state "
               "CHECK ((state = 'executed') = (reason_code IS NULL))")
    op.execute("ALTER TABLE coverage_rows ADD CONSTRAINT ck_coverage_rows_target_len "
               "CHECK (length(target) BETWEEN 1 AND 512)")
    op.execute("ALTER TABLE coverage_rows ADD CONSTRAINT ck_coverage_rows_capability_len "
               "CHECK (length(capability_id) BETWEEN 1 AND 128)")
    op.execute("ALTER TABLE coverage_rows ADD CONSTRAINT ck_coverage_rows_reason_code_len "
               "CHECK (reason_code IS NULL OR length(reason_code) BETWEEN 1 AND 64)")


def downgrade() -> None:
    op.drop_table("coverage_rows")

    op.execute("ALTER TABLE finding_occurrences DROP CONSTRAINT ck_finding_occurrences_observations_is_array")
    op.drop_column("finding_occurrences", "observations")

    op.execute("ALTER TABLE findings DROP CONSTRAINT ck_findings_cwe_id_shape")
    op.execute("ALTER TABLE findings DROP CONSTRAINT ck_findings_severity")
    op.drop_column("findings", "remediation")
    op.drop_column("findings", "severity")
    op.drop_column("findings", "cwe_id")

    op.execute("ALTER TABLE observations DROP CONSTRAINT ck_observations_payload_digest_sha256")
    op.drop_column("observations", "payload_digest")
    op.drop_column("observations", "identity")
    op.drop_column("observations", "rule_version")
    op.drop_column("observations", "capability_id")
