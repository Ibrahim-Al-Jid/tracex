"""A stored link the run could not confirm gets a coverage row of its own state.

ADR-057 splits the two answers a review gives about a declared link. A link naming a side that does not exist, or a
version that has been superseded, is refused with 422 and its reason, and writes nothing. A link that is stored and could
not be confirmed is a different statement: the owner's declaration exists, the run looked at it and could not confirm it,
so the run records that in the coverage table, in the scope it read.

That row carries `unverified`, which no check ever carries: a check that did not run is `skipped`, `failed` or
`not_applicable`, and none of those says "the declaration exists and its verdict is unknown". So the vocabulary widens to
eight, under the same constraint name, and the schema, this migration and a migrated database agree.

The row says it is not a check in the column every counter keys on: its `check_id` carries the `artifact-link:` prefix
(`coverage.LINK_CHECK_PREFIX`), so the run's check counts and its limitations leave it out while the report's coverage
records still carry it with the reason.

The downgrade puts the seven back. A database that holds an `unverified` row refuses that first step, and the refusal is
the honest answer: the alternative is deleting somebody's row to make a schema change go through. The rollback check runs
on an empty database, where there is nothing to refuse.
"""

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

_STATES = ("executed", "skipped", "unsupported", "not_applicable", "failed", "budget_limited", "unclaimed",
           "unverified")


def _set_states(states: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE coverage_records DROP CONSTRAINT IF EXISTS ck_coverage_records_state")
    values = ", ".join(f"'{state}'" for state in states)
    op.execute(f"ALTER TABLE coverage_records ADD CONSTRAINT ck_coverage_records_state CHECK (state IN ({values}))")


def upgrade() -> None:
    _set_states(_STATES)


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM coverage_records WHERE state = 'unverified') THEN "
        "RAISE EXCEPTION 'coverage_records holds unverified rows: a link row cannot be deleted to make a rollback go "
        "through'; "
        "END IF; END $$;"
    )
    _set_states(_STATES[:-1])
