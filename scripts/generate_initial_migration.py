#!/usr/bin/env python
"""Emit backend/migrations/versions/0001_r1_core.py as explicit, frozen DDL from schema.py.

Historical bootstrap utility for the initial core schema. Migration 0001 is frozen, and this script is the one thing
that can silently replace it: a plain run rewrites the file every database is built from, so the migration chain would
start from a schema no deployment was ever migrated with, and nothing would fail until a fresh environment met an old
one.

So a run writes nothing unless it is asked to, and even then only when the baseline is untouched:

    python scripts/generate_initial_migration.py --rewrite-frozen-baseline

A schema change is a new additive migration. `backend/tests/test_migrations.py::test_models_match_migrations` fails if
schema.py drifts from head, which is the check that keeps the two honest.
"""
from __future__ import annotations

import subprocess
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
OUT = Path(__file__).resolve().parents[1] / "backend" / "migrations" / "versions" / "0001_r1_core.py"
FLAG = "--rewrite-frozen-baseline"


def baseline_dirty() -> bool | None:
    """Whether the baseline has uncommitted changes, or None when git cannot say.

    A commit count alone is not enough: an edit that has not been committed yet is exactly the state a person is in when
    they run this by hand, and the file it would replace is no longer the one in history.
    """
    try:
        done = subprocess.run(["git", "-C", str(OUT.parent), "status", "--porcelain", "--", str(OUT)],
                              capture_output=True, text=True, check=False)
    except OSError:
        return None
    if done.returncode != 0:
        return None
    return bool(done.stdout.strip())


def main(argv: list[str]) -> int:
    if FLAG not in argv:
        print(f"refusing to write {OUT.name}: 0001 is the frozen baseline, and replacing it rewrites the first migration "
              f"every database is built from.\nA schema change is a new additive migration. To regenerate the baseline "
              f"deliberately, pass {FLAG}.", file=sys.stderr)
        return 1
    dirty = baseline_dirty()
    if dirty is not False:
        print(f"refusing to write {OUT.name} even with {FLAG}: "
              + ("it has uncommitted changes" if dirty else "git could not say whether it has uncommitted changes")
              + ", so the tree is not clean at 0001. Commit or revert, then run this again if the rewrite is what you "
                "mean.", file=sys.stderr)
        return 1
    OUT.write_text("\n".join(body), encoding="utf-8")
    print(f"wrote {OUT} ({len(statements)} statements)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
