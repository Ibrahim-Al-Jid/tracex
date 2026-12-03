"""D6: persisted review activity and committed checkpoints for partial recovery.

The physical schema (migration 0001) already carries ``run_checkpoints`` and ``agent_runs`` for this
work; nothing wrote or read them until now. This migration makes them usable for recovery:

* ``run_checkpoints`` gains a ``payload`` column for the small in-memory products of a committed unit
  that a resuming attempt cannot recompute from tables alone (today: the set of paths the tools
  reported as read). The rows become immutable attempt records (Blueprint 04: "checkpoints are
  immutable attempt records"), with the same purge exception every other immutable table carries.
* ``agent_runs`` gains the fields a persisted activity record needs: the stable unit the attempt
  belongs to (``unit_id``), the attempt number (an attempt is separate from task identity,
  Blueprint 04) and a safe reason code for a terminal state. One unique index makes a second attempt
  row for the same (run, unit, attempt) impossible, so a retried unit appends a new attempt instead
  of rewriting the old one.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE run_checkpoints ADD COLUMN payload JSONB")
    op.execute(
        "CREATE TRIGGER trg_run_checkpoints_immutable BEFORE UPDATE OR DELETE ON run_checkpoints "
        "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()"
    )
    # `reason` is not added here: migration 0014 (D5) already added the same public reason code column.
    op.execute(
        "ALTER TABLE agent_runs ADD COLUMN unit_id TEXT, ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1, "
        "ADD CONSTRAINT ck_agent_runs_attempt_positive CHECK (attempt >= 1)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agent_runs_run_id_unit_id_attempt ON agent_runs (run_id, unit_id, attempt) "
        "WHERE unit_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_agent_runs_run_id_unit_id_attempt")
    op.execute(
        "ALTER TABLE agent_runs DROP CONSTRAINT ck_agent_runs_attempt_positive, "
        "DROP COLUMN attempt, DROP COLUMN unit_id"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_checkpoints_immutable ON run_checkpoints")
    op.execute("ALTER TABLE run_checkpoints DROP COLUMN payload")
