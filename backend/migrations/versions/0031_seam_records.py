"""Two columns on observations, and a target on coverage records (detection catalogue, steps 0.1 and 0.3).

An observation is what an engine said. It could not name the check it belongs to - only the rule id was stored, and the
registry resolved the check at read time, which is a lookup in code rather than a join in SQL - and it could not say
which version of its rule produced it, so an engine's rule edit was invisible on the row it changed and an alias
collapse could not be seen either. This adds those two columns and nothing else.

``coverage_records`` already holds one row per check per scope with the six states and a unique key. What it could not
say is what a check was pointed at: a tree scanner is pointed at the snapshot, but a lockfile reader is pointed at each
lockfile, and a run that read three lockfiles and failed on one had no way to record which. A nullable-in-effect
``target`` column, defaulting to the snapshot, carries that without a second table and without a second vocabulary for
state. The unique key widens to include it, so one check per target is still one row.

No data rewrite. ``capability_id`` and ``rule_fingerprint`` are null on every row written before this migration, and a
null is a real state rather than a gap: an old row has no check id because the check was resolved from the rule at read
time, and the registry still resolves it that way for those rows. Existing coverage rows take the default target.

This migration was edited in place rather than added to. Nothing is merged, no database outside this branch has run it,
and a migration that creates a table and a second one that drops it would leave the history saying something that never
happened.
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("observations", sa.Column("capability_id", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("rule_fingerprint", sa.Text(), nullable=True))

    op.add_column("coverage_records", sa.Column("target", sa.Text(), nullable=False, server_default=sa.text("'.'")))
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT uq_coverage_records_run_id_scope_id_check_id")
    op.execute("ALTER TABLE coverage_records ADD CONSTRAINT uq_coverage_records_run_id_scope_id_check_id_target "
               "UNIQUE (run_id, scope_id, check_id, target)")
    op.execute("ALTER TABLE coverage_records ADD CONSTRAINT ck_coverage_records_target_len "
               "CHECK (length(target) BETWEEN 1 AND 512)")


def downgrade() -> None:
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT ck_coverage_records_target_len")
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT uq_coverage_records_run_id_scope_id_check_id_target")
    op.execute("ALTER TABLE coverage_records ADD CONSTRAINT uq_coverage_records_run_id_scope_id_check_id "
               "UNIQUE (run_id, scope_id, check_id)")
    op.drop_column("coverage_records", "target")

    op.drop_column("observations", "rule_fingerprint")
    op.drop_column("observations", "capability_id")
