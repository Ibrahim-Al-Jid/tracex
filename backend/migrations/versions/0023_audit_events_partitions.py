"""Audit and security events are partitioned by month, so retention can drop a partition.

ADR-027 makes both tables immutable by trigger: every UPDATE and every DELETE outside a project purge is rejected.
That is the invariant a retention job runs into, and Ibrahim Hamdy decided on 2026-12-05 to keep the invariant and
partition instead: a partition is dropped whole, which is a schema operation, not a row delete, so nothing the trigger
protects is ever deleted row by row.

Each table becomes PARTITION BY RANGE on its own timestamp (``occurred_at`` for audit events, ``created_at`` for
security events), one partition per calendar month named ``<table>_YYYY_MM``. The primary key gains the partition key,
because a unique constraint on a partitioned table has to include it. The immutability trigger is created on the parent
and Postgres propagates it to every partition, present and future, so a row in a partition cannot be deleted either.
Every other constraint, index and foreign key is recreated as it was.

Partitions are created for every month that holds rows plus the current month and two ahead, so an insert never lands
outside a partition. The maintenance pass keeps that window open (``modules.maintenance.service``).
"""

from alembic import op

revision = "0023"
#: 0022 (snapshot exclusions) landed first, so this revises 0022 and the chain has one head. It does not depend on
#: that migration's column; the order is only what keeps alembic at a single head.
down_revision = "0022"
branch_labels = None
depends_on = None

#: table -> (partition key column, extra columns and constraints, indexes)
TABLES = {
    "audit_events": (
        "occurred_at",
        """id UUID DEFAULT gen_random_uuid() NOT NULL,
           project_id UUID,
           actor_id UUID,
           event_type TEXT NOT NULL,
           target_id TEXT,
           request_id TEXT NOT NULL,
           outcome TEXT NOT NULL,
           policy_version TEXT,
           occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
           CONSTRAINT pk_audit_events PRIMARY KEY (id, occurred_at),
           CONSTRAINT ck_audit_events_outcome CHECK (outcome IN ('allowed', 'denied', 'error')),
           CONSTRAINT fk_audit_events_project_id_projects FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE SET NULL,
           CONSTRAINT fk_audit_events_actor_id_accounts FOREIGN KEY (actor_id) REFERENCES accounts (id) ON DELETE RESTRICT""",
        ["CREATE INDEX ix_audit_events_actor_id ON audit_events (actor_id)",
         "CREATE INDEX ix_audit_events_project_id ON audit_events (project_id)",
         "CREATE INDEX ix_audit_events_project_id_occurred_at ON audit_events (project_id, occurred_at)"],
    ),
    "security_events": (
        "created_at",
        """id UUID DEFAULT gen_random_uuid() NOT NULL,
           project_id UUID,
           type TEXT NOT NULL,
           safe_details JSONB DEFAULT '{}'::jsonb NOT NULL,
           severity TEXT NOT NULL,
           created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
           CONSTRAINT pk_security_events PRIMARY KEY (id, created_at),
           CONSTRAINT ck_security_events_severity CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
           CONSTRAINT fk_security_events_project_id_projects FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE SET NULL""",
        ["CREATE INDEX ix_security_events_project_id ON security_events (project_id)"],
    ),
}


def _partition(table: str, key: str, ddl: str, indexes: list[str]) -> None:
    # The interpolated values are the module's own table definitions, never input: noqa S608 on the statements below.
    op.execute(f"CREATE TABLE {table}_rows AS SELECT * FROM {table}")  # noqa: S608
    op.execute(f"DROP TABLE {table}")  # noqa: S608
    op.execute(f"CREATE TABLE {table} ({ddl}) PARTITION BY RANGE ({key})")  # noqa: S608
    # Every month that holds rows, then the current month and two ahead: an insert never lands outside a partition.
    months = f"""
        DO $$
        DECLARE m timestamp with time zone; stop timestamp with time zone;
        BEGIN
            SELECT date_trunc('month', coalesce(min({key}), now())) INTO m FROM {table}_rows;
            stop := date_trunc('month', now()) + interval '3 months';
            WHILE m < stop LOOP
                EXECUTE format('CREATE TABLE {table}_%s PARTITION OF {table} FOR VALUES FROM (%L) TO (%L)',
                               to_char(m, 'YYYY_MM'), m, m + interval '1 month');
                m := m + interval '1 month';
            END LOOP;
        END $$;
    """  # noqa: S608
    op.execute(months)
    op.execute(f"INSERT INTO {table} SELECT * FROM {table}_rows")  # noqa: S608
    op.execute(f"DROP TABLE {table}_rows")  # noqa: S608
    for statement in indexes:
        op.execute(statement)
    op.execute(f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "  # noqa: S608
               f"FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()")


def upgrade() -> None:
    for table, (key, ddl, indexes) in TABLES.items():
        _partition(table, key, ddl, indexes)


def downgrade() -> None:
    for table, (key, ddl, indexes) in TABLES.items():
        plain = ddl.replace(f"PRIMARY KEY (id, {key})", "PRIMARY KEY (id)")
        op.execute(f"CREATE TABLE {table}_rows AS SELECT * FROM {table}")  # noqa: S608
        op.execute(f"DROP TABLE {table}")  # noqa: S608
        op.execute(f"CREATE TABLE {table} ({plain})")
        op.execute(f"INSERT INTO {table} SELECT * FROM {table}_rows")  # noqa: S608
        op.execute(f"DROP TABLE {table}_rows")  # noqa: S608
        for statement in indexes:
            op.execute(statement)
        op.execute(f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION tracex_forbid_mutation()")
