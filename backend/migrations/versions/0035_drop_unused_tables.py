"""Two tables nothing writes are dropped: security_events and project_memory.

`security_events` was created in 0001, protected by a trigger in 0002, kept across a purge in 0005, repartitioned by
month in 0023 and pruned by the maintenance pass — and no INSERT names it anywhere in the backend. Refusals and
integrity failures go to `audit_events` and to the log. `project_memory` declared facts with provenance, an expiry and
a trust state, and no feature ever wrote one.

A reader of the schema plans on both existing, which is worse than their absence. They come back with the change that
writes them, in the same commit, the way `evidence_links` is written at publish from now on.
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

SECURITY_EVENTS_DDL = """
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    project_id UUID,
    type TEXT NOT NULL,
    safe_details JSONB DEFAULT '{}'::jsonb NOT NULL,
    severity TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_security_events PRIMARY KEY (id, created_at),
    CONSTRAINT ck_security_events_severity CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
    CONSTRAINT fk_security_events_project_id_projects FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE SET NULL
"""

PROJECT_MEMORY_DDL = """
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    project_id UUID NOT NULL,
    fact_ref TEXT NOT NULL,
    provenance JSONB NOT NULL,
    expiry TIMESTAMP WITH TIME ZONE,
    trust_state TEXT DEFAULT 'untrusted' NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_project_memory PRIMARY KEY (id),
    CONSTRAINT uq_project_memory_project_id_id UNIQUE (project_id, id),
    CONSTRAINT fk_project_memory_project_id_projects FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT,
    CONSTRAINT ck_project_memory_trust_state CHECK (trust_state IN ('untrusted', 'verified', 'quarantined'))
"""


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS security_events CASCADE")
    op.execute("DROP TABLE IF EXISTS project_memory CASCADE")


def downgrade() -> None:
    """Restore both tables as 0001, 0002 and 0023 left them: partitioned, indexed and immutable."""
    op.execute(f"CREATE TABLE security_events ({SECURITY_EVENTS_DDL}) PARTITION BY RANGE (created_at)")
    op.execute("CREATE INDEX ix_security_events_project_id ON security_events (project_id)")
    rows = op.get_bind().execute(
        sa.text("SELECT to_char(date_trunc('month', now()) + (n || ' month')::interval, 'YYYY_MM') "
                "FROM generate_series(0, 2) AS n")).scalars().all()
    for month in rows:
        first = f"'{month[:4]}-{month[5:]}-01 00:00:00+00'::timestamptz"
        op.execute(f"CREATE TABLE security_events_{month} PARTITION OF security_events "
                   f"FOR VALUES FROM ({first}) TO ({first} + interval '1 month')")
    op.execute("CREATE TRIGGER trg_security_events_immutable BEFORE UPDATE OR DELETE ON security_events "
               "FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()")
    op.execute(f"CREATE TABLE project_memory ({PROJECT_MEMORY_DDL})")
