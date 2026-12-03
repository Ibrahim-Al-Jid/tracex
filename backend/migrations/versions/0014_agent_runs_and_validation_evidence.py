"""Specialist runs and validation evidence (D5, R1.5).

``agent_runs`` gains the agent id, the task key, a public reason code and its own start and end, so a run's specialists
can be shown with their state after a reload (TRX-05). ``validation_decisions`` gains the evidence level, the predicate
results and the contradictions behind a decision (TRX-18). All columns are nullable: rows written before this exist.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, kind in (("agent_id", sa.Text()), ("task_key", sa.Text()), ("reason", sa.Text()),
                       ("started_at", sa.DateTime(timezone=True)), ("ended_at", sa.DateTime(timezone=True))):
        op.add_column("agent_runs", sa.Column(name, kind, nullable=True))
    op.create_check_constraint("agent_id", "agent_runs", "agent_id IS NULL OR agent_id ~ '^AGT-[0-9]{3}$'")
    op.add_column("validation_decisions", sa.Column("evidence_level", sa.Text(), nullable=True))
    op.add_column("validation_decisions", sa.Column("predicate_results", postgresql.JSONB(), nullable=True))
    op.add_column("validation_decisions", sa.Column("contradictions", postgresql.JSONB(), nullable=True))
    op.create_check_constraint("evidence_level", "validation_decisions",
                               "evidence_level IS NULL OR evidence_level IN ('E0','E1','E2','E3','E4')")


def downgrade() -> None:
    op.drop_constraint("evidence_level", "validation_decisions", type_="check")
    for name in ("contradictions", "predicate_results", "evidence_level"):
        op.drop_column("validation_decisions", name)
    op.drop_constraint("agent_id", "agent_runs", type_="check")
    for name in ("ended_at", "started_at", "reason", "task_key", "agent_id"):
        op.drop_column("agent_runs", name)
