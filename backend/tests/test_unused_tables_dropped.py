"""Two tables nothing wrote are gone, and the schema says so.

`security_events` was created, protected, kept across a purge, repartitioned and pruned by the maintenance pass, and no
INSERT named it: refusals and integrity failures go to `audit_events` and the log. `project_memory` declared facts with
provenance, an expiry and a trust state and no feature wrote one. `indexed_symbols` and `code_edges` were written on
every review and never read back: the index lives in memory for the run. A schema that declares a stream, a memory and a
queryable index nobody reads misleads the next reader into planning on them, which is what this test keeps from coming
back quietly.
"""

from __future__ import annotations

from sqlalchemy import text

from tracex.infrastructure.database import schema

DROPPED = ("security_events", "project_memory", "indexed_symbols", "code_edges")


def test_the_schema_declares_neither_table() -> None:
    assert [name for name in DROPPED if name in schema.metadata.tables] == []


def test_the_database_has_neither_table(engine) -> None:  # type: ignore[no-untyped-def]
    with engine.connect() as conn:
        present = [name for name in DROPPED
                   if conn.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": name}).scalar_one()]
    assert present == []


def test_the_partition_pass_names_only_tables_that_exist() -> None:
    from tracex.modules.maintenance.service import PARTITIONED

    assert set(PARTITIONED) <= set(schema.metadata.tables)
    assert "security_events" not in PARTITIONED
