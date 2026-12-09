"""The engine writes only the tables it owns; every other row is written by the feature that owns it.

The engine drives a review, and a driver that writes every table it passes is how a codebase ends up with two places
that know what a report row looks like. The rule this test keeps:

* **The engine's own six**: ``agent_runs``, ``run_checkpoints``, ``tool_runs``, ``resource_usage``,
  ``coverage_records`` and ``observations``. Every one of them exists to describe the run, nothing outside the run
  writes them, and nothing outside the run reads them. They are written in ``engine/state.py``,
  ``engine/recovery.py`` and ``engine/checkpoints.py``. ``model_usage`` left this list in phase 4, when the usage
  sink's own module took the write.
* **Routed, not owned**: ``review_runs`` and its scope and manifest (``modules/reviews/runs.py``), ``stage_runs``
  (``modules/reviews/stages.py``), ``reports`` (``modules/reviews/report.py``), ``evidence`` and the findings rows
  (``modules/findings/service.py``), ``assets`` (``modules/assets/service.py``), ``projects``
  (``modules/projects/service.py``), ``source_snapshots`` and the index (``modules/inventory``), and ``jobs``
  (``infrastructure/jobs/leases.py``). Something outside the run writes or reads each of them, so each already had an
  owner and the engine calls it.

The test reads the source rather than a running database, so it covers a statement nobody has executed yet, which is
exactly the statement that drifts. It reads every string constant in the package, not only the ones a ``text(...)``
call wraps, so a statement is found whether it is single-quoted, double-quoted, triple-quoted, passed to
``exec_driver_sql``, concatenated across lines or handed to a helper; the earlier version matched only
``text("...")`` and a second writer written three other ways went past it.

What a static check cannot see is listed in ``UNSEEN``, one line per shape with why it is out of reach, and a test pins
that list: an entry added without a reason fails, and a list that quietly empties fails too.
"""

from __future__ import annotations

import re
from pathlib import Path

from tracex.core.limits import repo_root

ENGINE = repo_root() / "backend" / "src" / "tracex" / "engine"

def _schema_tables() -> frozenset[str]:
    """Every table the database has, read from the schema module's own declarations."""
    source = (repo_root() / "backend" / "src" / "tracex" / "infrastructure" / "database" / "schema.py").read_text(
        encoding="utf-8")
    return frozenset(re.findall(r'^[a-z_]+ = table\(\s*\n?\s*"([a-z_]+)"', source, re.MULTILINE))


#: Every table in the database, which is what a statement's table name has to be.
SCHEMA = _schema_tables()

#: The tables the engine writes, and the only ones it may name in a statement.
OWNED = (
    "agent_runs",
    "run_checkpoints",
    "tool_runs",
    "resource_usage",
    "coverage_records",
    "observations",
)

#: Tables with an owner outside the engine. Named here so the failure message says who owns the row.
ROUTED = {
    "review_runs": "modules/reviews/runs.py",
    "run_scopes": "modules/reviews/runs.py",
    "run_manifests": "modules/reviews/runs.py",
    "review_budgets": "modules/reviews/runs.py",
    "stage_runs": "modules/reviews/stages.py",
    "reports": "modules/reviews/report.py",
    "evidence": "modules/findings/service.py",
    "findings": "modules/findings/service.py",
    "finding_occurrences": "modules/findings/service.py",
    "candidates": "modules/findings/service.py",
    "validation_decisions": "modules/findings/service.py",
    "risk_assessments": "modules/findings/service.py",
    "assets": "modules/assets/service.py",
    "artifact_versions": "modules/assets/service.py",
    "artifacts": "modules/assets/service.py",
    "projects": "modules/projects/service.py",
    "accounts": "modules/identity/service.py",
    "source_snapshots": "modules/inventory/service.py",
    "indexed_files": "modules/code_intelligence/persist.py",
    "model_connections": "modules/model_connections/selection.py",
    "model_usage": "modules/model_connections/usage.py",
    "jobs": "infrastructure/jobs/leases.py",
}

#: A write is a statement that changes rows. The table name is read from the statement itself, so the check does not
#: depend on which call carried it or how the string was quoted.
WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_][a-z0-9_]*)\s*(?:\(|SET\b|VALUES\b|WHERE\b)",
                   re.IGNORECASE)

#: A statement split across constants leaves the verb and the table at the end of one fragment and the rest in the next:
#: ``"UPDATE review_runs " + "SET state = :s"``. The table has to be a real one for this to count, so a sentence that
#: ends in "update the profile" is not a write.
FRAGMENT = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_][a-z0-9_]*)\s*$", re.IGNORECASE)

#: Shapes no static read of the source can catch, each with what it would take. Pinned by a test below.
UNSEEN: tuple[tuple[str, str], ...] = (
    ("a table name assembled at run time", "the string does not contain the name, so nothing here can compare it; "
     "the one such statement is the project purge in modules/projects/service.py, outside this package"),
    ("a statement built by joining a list of fragments", "the fragments are separate constants; a reader would have to "
     "evaluate the join, which is running the code"),
    ("a write issued through a helper in another package", "this file reads the engine's own source; a helper's "
     "statement is checked where the helper lives, by the test over that package"),
)


def _strings(path: Path) -> list[str]:
    """Every string constant in a file, f-string parts included: the statement is in the text, not in the call."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            found.append("".join(part.value for part in node.values
                                  if isinstance(part, ast.Constant) and isinstance(part.value, str)))
    return found


def _tables_in(statement: str) -> set[str]:
    """The tables a statement writes: the whole-statement read, plus the fragment a split statement leaves behind."""
    whole = {match.group(1).lower() for match in WRITE.finditer(statement)}
    split = {match.group(1).lower() for match in FRAGMENT.finditer(statement)} & SCHEMA
    return whole | split


def _statements() -> list[tuple[str, str]]:
    """Every statement in the engine package that writes rows, with the file it is in."""
    found: list[tuple[str, str]] = []
    for path in sorted(ENGINE.rglob("*.py")):
        for text_ in _strings(path):
            if WRITE.search(text_) or _tables_in(text_):
                found.append((path.relative_to(ENGINE.parent).as_posix(), text_))
    return found


def test_the_engine_issues_no_statement_against_a_table_it_does_not_own() -> None:
    offenders: dict[str, list[str]] = {}
    for where, statement in _statements():
        for table in _tables_in(statement):
            if table in ROUTED:
                offenders.setdefault(f"{where} -> {table} (owner: {ROUTED[table]})", []).append(statement.strip()[:90])
    assert offenders == {}, "the engine writes a table it does not own:\n" + "\n".join(sorted(offenders))


def test_every_table_a_statement_names_is_a_table_in_the_schema() -> None:
    """A typo or a name that is not a table would slip past the check above; the schema is the list of real ones."""
    unknown = {table for _, statement in _statements()
               for table in {match.group(1).lower() for match in WRITE.finditer(statement)} if table not in SCHEMA}
    assert unknown == set(), f"the engine writes a name the schema does not have: {sorted(unknown)}"


def test_the_engine_still_names_the_tables_it_does_own() -> None:
    """A resolver that found no statements would pass the test above; the engine has to keep writing its own rows."""
    named = {table for _, statement in _statements() for table in _tables_in(statement) if table in OWNED}
    assert named == set(OWNED), f"the engine stopped naming {sorted(set(OWNED) - named)}"


def test_every_routed_table_has_an_owner_that_exists() -> None:
    """The owner column is not prose: each module it names is in the tree."""
    source = repo_root() / "backend" / "src" / "tracex"
    missing = [owner for owner in ROUTED.values() if not (source / owner).exists()]
    assert missing == [], f"routed tables name owners that do not exist: {missing}"


def test_the_shapes_a_static_check_cannot_see_are_listed_with_a_reason() -> None:
    """The list of what this file cannot catch is the honest half of it, so it is pinned rather than remembered."""
    assert UNSEEN, "the list of shapes this check cannot see is empty, which would claim the check sees everything"
    for shape, why in UNSEEN:
        assert shape.strip() and why.strip(), (shape, why)


def test_the_schema_list_is_read_from_the_schema_not_typed_here() -> None:
    """The table names come from `infrastructure/database/schema.py`, so a new table cannot be written by accident."""
    assert len(SCHEMA) >= 40, sorted(SCHEMA)
    assert set(OWNED) <= SCHEMA and set(ROUTED) <= SCHEMA
