"""A coverage row can say a check was seen and no capability owns it.

A scanner with bundled checks finds things the catalogue has no capability for: 26 of the 38 check ids trivy reports
over the detection catalogue fixtures are unregistered. Those findings are not published, because an unregistered check has no
reviewed weakness record, no severity policy and no remediation behind it, but they are no longer dropped silently
either. The run lists them as `unclaimed`, one row per check id with its severity, its count and one example path.

`unclaimed` is a seventh coverage state rather than a reuse of `unsupported`, which means a framework this scope does
not analyse. An unsupported framework is a scope decision; an unclaimed check is backlog. Neither makes a run partial,
and both have to be visible to a reader of the coverage section.

The constraint is rewritten under the same name, so the schema and a migrated database agree.
"""

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

_STATES = ("executed", "skipped", "unsupported", "not_applicable", "failed", "budget_limited", "unclaimed")


def upgrade() -> None:
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT IF EXISTS ck_coverage_records_state")
    values = ", ".join(f"'{state}'" for state in _STATES)
    op.execute(f"ALTER TABLE coverage_records ADD CONSTRAINT ck_coverage_records_state CHECK (state IN ({values}))")


def downgrade() -> None:
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT IF EXISTS ck_coverage_records_state")
    values = ", ".join(f"'{state}'" for state in _STATES[:-1])
    op.execute(f"ALTER TABLE coverage_records ADD CONSTRAINT ck_coverage_records_state CHECK (state IN ({values}))")
