#!/usr/bin/env python
"""Emit backend/migrations/versions/0001_r1_core.py as explicit, frozen DDL from schema.py.

Historical bootstrap utility for the initial core schema. Migration 0001 is frozen: do not run this utility against the existing project. Write a new additive migration for schema changes.
`backend/tests/test_migrations.py::test_models_match_migrations` fails if schema.py drifts from head.
"""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable
from sqlalchemy.sql.ddl import sort_tables_and_constraints

from tracex.infrastructure.database import schema

dialect = postgresql.dialect()
statements: list[str] = []
drops: list[str] = []
ordered, _ = (sort_tables_and_constraints(schema.metadata.tables.values()), None)
deferred = []
for table, constraints in ordered:
    if table is None:
        deferred.extend(constraints)
        continue
    statements.append(str(CreateTable(table).compile(dialect=dialect)).strip())
    for index in sorted(table.indexes, key=lambda i: i.name or ""):
        statements.append(str(CreateIndex(index).compile(dialect=dialect)).strip())
    drops.append(f"DROP TABLE IF EXISTS {table.name} CASCADE")
for constraint in deferred:
    statements.append(str(AddConstraint(constraint).compile(dialect=dialect)).strip())

body = ['"""R1 core schema (frozen DDL generated from schema.py by scripts/generate_initial_migration.py).',
        "", 'Revision ID: 0001', 'Revises:', '"""', "from alembic import op", "",
        'revision = "0001"', "down_revision = None", "branch_labels = None", "depends_on = None", "", "STATEMENTS = ["]
for s in statements:
    body.append("    " + repr(" ".join(s.split())) + ",")
body += ["]", "", "DROPS = ["]
for s in reversed(drops):
    body.append("    " + repr(s) + ",")
body += ["]", "", "", "def upgrade() -> None:", "    for statement in STATEMENTS:", "        op.execute(statement)", "",
         "", "def downgrade() -> None:", "    for statement in DROPS:", "        op.execute(statement)", ""]
out = Path(__file__).resolve().parents[1] / "backend" / "migrations" / "versions" / "0001_r1_core.py"
out.write_text("\n".join(body), encoding="utf-8")
print(f"wrote {out} ({len(statements)} statements)", file=sys.stderr)
