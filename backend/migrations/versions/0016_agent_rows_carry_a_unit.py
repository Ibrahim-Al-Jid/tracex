"""D5 agent rows carry a unit id, so the one-attempt-per-unit index guards them too.

Migration 0015 made ``uq_agent_runs_run_id_unit_id_attempt`` unique over (run, unit, attempt) for rows with a unit id.
D5 specialist and reviewer rows were written without one, so the index did not guard them: a re-run of the specialist
stage after a crash inserted a second row per agent and nothing noticed. Every row that names an agent now names a
unit as well. Rows written before this migration get a unit id of their own (``d5:legacy:<row id>``) so the new
constraint holds for them.
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE agent_runs SET unit_id = 'd5:legacy:' || id::text WHERE agent_id IS NOT NULL AND unit_id IS NULL")
    op.create_check_constraint("agent_has_unit", "agent_runs", "agent_id IS NULL OR unit_id IS NOT NULL")


def downgrade() -> None:
    op.drop_constraint("agent_has_unit", "agent_runs", type_="check")
