"""The owner declares how an asset is reached, and the risk assessment keeps the declaration it used (ADR-036).

Blueprint 05 escalates one band for a validated finding on a confirmed exposed critical asset. Nothing in a repository
says whether it is reachable from the internet, so code cannot confirm exposure and a guess would either invent an
escalation or hide one. The declaration is therefore the asset owner's, stored on the asset, and it defaults to
``unknown``, which changes no priority.

* ``assets.exposure`` is new: ``unknown``, ``internal`` or ``internet``, default ``unknown``.
* ``assets.criticality`` existed since the core schema but nothing could set it and it defaulted to ``medium``, a claim
  no person made. The default is now ``unknown`` and the rows that carry the old default are moved to it: no code path
  could have written ``medium`` on purpose before this migration, so nothing declared is lost.
* ``risk_assessments.exposure`` and ``risk_assessments.asset_criticality`` record what the assessment read. They are
  null on the rows policy 2 wrote, which read neither, and set on every row policy 3 writes, so a later change to the
  asset does not rewrite the reasoning of an assessment that is already stored.
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

STATEMENTS = [
    "ALTER TABLE assets ADD COLUMN exposure TEXT DEFAULT 'unknown' NOT NULL",
    "ALTER TABLE assets ALTER COLUMN criticality SET DEFAULT 'unknown'",
    # The old check does not allow 'unknown', so it goes before the rows move: on a database that already holds an asset
    # the UPDATE below is what makes them 'unknown', and it has to be legal while it runs.
    "ALTER TABLE assets DROP CONSTRAINT ck_assets_criticality",
    "UPDATE assets SET criticality='unknown' WHERE criticality='medium'",
    "ALTER TABLE assets ADD CONSTRAINT ck_assets_criticality "
    "CHECK (criticality IN ('unknown', 'low', 'medium', 'high', 'critical'))",
    "ALTER TABLE assets ADD CONSTRAINT ck_assets_exposure CHECK (exposure IN ('unknown', 'internal', 'internet'))",
    "ALTER TABLE risk_assessments ADD COLUMN exposure TEXT",
    "ALTER TABLE risk_assessments ADD COLUMN asset_criticality TEXT",
    "ALTER TABLE risk_assessments ADD CONSTRAINT ck_risk_assessments_exposure "
    "CHECK (exposure IS NULL OR exposure IN ('unknown', 'internal', 'internet'))",
    "ALTER TABLE risk_assessments ADD CONSTRAINT ck_risk_assessments_asset_criticality "
    "CHECK (asset_criticality IS NULL OR asset_criticality IN ('unknown', 'low', 'medium', 'high', 'critical'))",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE risk_assessments DROP CONSTRAINT ck_risk_assessments_asset_criticality")
    op.execute("ALTER TABLE risk_assessments DROP CONSTRAINT ck_risk_assessments_exposure")
    op.execute("ALTER TABLE risk_assessments DROP COLUMN asset_criticality")
    op.execute("ALTER TABLE risk_assessments DROP COLUMN exposure")
    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_exposure")
    op.execute("ALTER TABLE assets DROP CONSTRAINT ck_assets_criticality")
    op.execute("ALTER TABLE assets ADD CONSTRAINT ck_assets_criticality "
               "CHECK (criticality IN ('low', 'medium', 'high', 'critical'))")
    op.execute("ALTER TABLE assets ALTER COLUMN criticality SET DEFAULT 'medium'")
    op.execute("ALTER TABLE assets DROP COLUMN exposure")
