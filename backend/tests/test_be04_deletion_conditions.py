"""The two conditions the BE-04.03 deletion rows must satisfy before either removal lands.

Row 1 (`IMMUTABLE_TABLES` in `infrastructure/database/schema.py`): append-only enforcement is the database's, through
the triggers migration 0002 creates. This test proves that enforcement holds without the tuple: every table 0002
covers carries its trigger in a migrated database, and a write the trigger must reject is rejected. The row-level
rejection is exercised on `artifact_versions`, a table the trigger list and the tuple both name and that
`make_world` populates; the other tables are covered at trigger level, because a row-level probe needs a row and a
BEFORE UPDATE trigger does not fire on an empty table.

Row 2 (the three `OMIT_*` aliases in `agents/context.py`): the reason strings belong to
`agents/models/scope.py`. This test proves the builder's emitted reasons are the scope module's own values, and
that the builder holds no literal copy of one, so no reason string can change when the aliases go.
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from tests.test_d5_units import SRC as TASK_SRC
from tests.test_d5_units import _item, _task, _world

from helpers import make_world
from tracex.agents import context as ctxmod
from tracex.agents.models import scope
from tracex.infrastructure.database import schema

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION_0002 = BACKEND / "migrations" / "versions" / "0002_immutability_triggers.py"
CONTEXT = BACKEND / "src" / "tracex" / "agents" / "context.py"


def _migration_0002_tables() -> tuple[str, ...]:
    """The tables migration 0002 puts a mutation trigger on, read from the migration itself."""
    spec = importlib.util.spec_from_file_location("_m0002_immutability", MIGRATION_0002)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return tuple(module.TABLES)


#: Tables migration 0002 protects that a later migration drops, and which one. A trigger cannot outlive its table, so
#: the enforcement these tests assert is the enforcement of the tables the tree still has.
DROPPED_LATER = {"security_events": "0035"}


def _live_tables() -> tuple[str, ...]:
    return tuple(table for table in _migration_0002_tables() if table not in DROPPED_LATER)


def _triggers(conn) -> dict[str, str]:  # type: ignore[no-untyped-def]
    rows = conn.execute(text(
        "SELECT c.relname, t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE NOT t.tgisinternal"
    )).all()
    return {f"{rel}:{name}": enabled for rel, name, enabled in rows}


def test_append_only_enforcement_holds_without_the_tuple(engine) -> None:  # type: ignore[no-untyped-def]
    tables = _live_tables()
    assert len(_migration_0002_tables()) == 12, f"migration 0002 covers {len(_migration_0002_tables())} tables, expected 12"

    with engine.connect() as conn:
        triggers = _triggers(conn)
    for table in tables:
        key = f"{table}:trg_{table}_immutable"
        assert key in triggers, f"{table} has no mutation trigger in a migrated database"
        assert triggers[key] == "O", f"{key} exists but is not enabled (tgenabled={triggers[key]})"

    make_world(engine, with_artifact_version=True)
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE artifact_versions SET size_bytes = size_bytes + 1"))
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("DELETE FROM artifact_versions"))


def test_the_tuple_is_not_what_enforces_immutability(engine) -> None:  # type: ignore[no-untyped-def]
    """Whatever the tuple lists, the trigger set is the migration's: it is not read to build or check it."""
    tables = set(_live_tables())
    with engine.connect() as conn:
        triggers = _triggers(conn)
    trigger_tables = {key.split(":")[0] for key in triggers if key.endswith("_immutable")}
    assert tables <= trigger_tables, f"migration tables without a trigger: {sorted(tables - trigger_tables)}"
    if hasattr(schema, "IMMUTABLE_TABLES"):
        assert set(schema.IMMUTABLE_TABLES) != tables, "the tuple has become the trigger source of truth"
        assert set(schema.IMMUTABLE_TABLES) > tables


def _scope_codes() -> dict[str, str]:
    """Every reason code the scope module owns, as value -> attribute name."""
    return {getattr(scope, name): name for name in dir(scope)
            if name.isupper() and isinstance(getattr(scope, name), str) and name != "LANGUAGES_FILE"}


def test_builder_reasons_come_from_scope(tmp_path) -> None:
    codes = _scope_codes()
    assert {"code_sharing_disabled", "unsupported_language", "generated_or_vendored"} <= set(codes)

    root, files = _world(tmp_path)
    off = ctxmod.build_context(TASK_SRC, _task(_item(line=2)), root=root, files=files, index=None, weaknesses={},
                               max_file_bytes=10**6, share_code=False)
    assert [o.reason for o in off.omissions] == [scope.CODE_SHARING_DISABLED], "the reason is not the scope module's"

    (tmp_path / "gen").mkdir()
    root2, files2 = _world(tmp_path / "gen", b"a\nb\nc\n", name="app.min.js")
    gen = ctxmod.build_context(TASK_SRC, _task(_item(path="app.min.js", line=2)), root=root2, files=files2, index=None,
                               weaknesses={}, max_file_bytes=10**6, share_code=True)
    assert [o.reason for o in gen.omissions] == [scope.GENERATED_OR_VENDORED]


def test_the_builder_holds_no_literal_copy_of_a_scope_code() -> None:
    """A module constant may carry a scope code only by naming it through the scope module."""
    codes = _scope_codes()
    tree = ast.parse(CONTEXT.read_text(encoding="utf-8"))
    offenders = []
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Constant):
            continue
        if node.value.value in codes:
            source = ast.get_source_segment(CONTEXT.read_text(encoding="utf-8"), node.value) or ""
            if not source.startswith("scope."):
                offenders.append((ast.get_source_segment(CONTEXT.read_text(encoding="utf-8"), node) or "")[:80])
    assert offenders == [], f"the builder hardcodes a scope reason string: {offenders}"


#: Every table the frozen tuple names. Migration 0002 protects the first eleven; 0007, 0013 and 0015 protect the last
#: three under the same trigger name, which is why the tuple carries names 0002 never listed. Held as a literal here so
#: the protection is asserted on its own, and keeps being asserted after the tuple is deleted.
PROTECTED = (
    "artifact_versions", "run_manifests", "evidence", "validation_decisions", "reports", "audit_events",
    "model_usage", "finding_evidence", "evidence_links", "candidate_evidence", "scope_artifacts",
    "finding_overrides",              # migration 0007
    "model_connection_verification_history",  # migration 0013
    "run_checkpoints",                # migration 0015
)


def test_every_table_the_frozen_tuple_names_is_protected(engine) -> None:  # type: ignore[no-untyped-def]
    """The tuple drifted past migration 0002; it did not name an unprotected table."""
    with engine.connect() as conn:
        triggers = _triggers(conn)
    unprotected = [t for t in PROTECTED if triggers.get(f"{t}:trg_{t}_immutable") != "O"]
    assert unprotected == [], f"immutable by intent and by the schema, but no enabled trigger: {unprotected}"
    assert set(_live_tables()) < set(PROTECTED), "the three later migrations are still the difference"


def test_a_table_a_later_migration_dropped_is_really_gone(engine) -> None:  # type: ignore[no-untyped-def]
    """The exemption above names a table that is absent, so it cannot hide one that is still there."""
    with engine.connect() as conn:
        for table, migration in DROPPED_LATER.items():
            present = conn.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table}).scalar_one()
            assert not present, f"{table} is exempted as dropped by {migration} but the database has it"
