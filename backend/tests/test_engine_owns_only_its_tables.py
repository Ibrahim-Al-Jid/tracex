"""The engine writes only the tables it owns; every other row is written by the feature that owns it.

The engine drives a review, and a driver that writes every table it passes is how a codebase ends up with two places
that know what a report row looks like. The rule this test keeps:

* **The engine's own seven**: ``agent_runs``, ``run_checkpoints``, ``tool_runs``, ``model_usage``,
  ``resource_usage``, ``coverage_records`` and ``observations``. Every one of them exists to describe the run, nothing
  outside the run writes them, and nothing outside the run reads them. They are written in ``engine/state.py``,
  ``engine/recovery.py``, ``engine/checkpoints.py`` and ``engine/units.py``.
* **Routed, not owned**: ``review_runs`` and its scope and manifest (``modules/reviews/runs.py``), ``stage_runs``
  (``modules/reviews/stages.py``), ``reports`` (``modules/reviews/report.py``), ``evidence`` and the findings rows
  (``modules/findings/service.py``), ``assets`` (``modules/assets/service.py``), ``projects``
  (``modules/projects/service.py``), ``source_snapshots`` and the index (``modules/inventory``), and ``jobs``
  (``infrastructure/jobs/leases.py``). Something outside the run writes or reads each of them, so each already had an
  owner and the engine calls it.

The test reads the source rather than a running database, so it covers a statement nobody has executed yet, which is
exactly the statement that drifts. What it cannot see is SQL assembled from a variable table name; there is one of
those, the project purge, and it lives in ``modules/projects`` rather than the engine.
"""

from __future__ import annotations

import re

from tracex.core.limits import repo_root

ENGINE = repo_root() / "backend" / "src" / "tracex" / "engine"

#: The tables the engine writes, and the only ones it may name in a statement.
OWNED = (
    "agent_runs",
    "run_checkpoints",
    "tool_runs",
    "model_usage",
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
    "occurrences": "modules/findings/service.py",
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
    "jobs": "infrastructure/jobs/leases.py",
}

SQL = re.compile(r'text\(\s*f?"([^"]*)"', re.DOTALL)


def _statements() -> list[tuple[str, str]]:
    """Every SQL string literal in the engine package, with the file it is in."""
    found: list[tuple[str, str]] = []
    for path in sorted(ENGINE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for statement in SQL.findall(source):
            found.append((path.relative_to(ENGINE.parent).as_posix(), statement))
    return found


def test_the_engine_issues_no_statement_against_a_table_it_does_not_own() -> None:
    offenders: dict[str, list[str]] = {}
    for where, statement in _statements():
        for table, owner in ROUTED.items():
            # A word boundary, so `assets` does not match `artifact_assets_id` and `reports` does not match `reported`.
            if re.search(rf"\b{table}\b", statement, re.IGNORECASE):
                offenders.setdefault(f"{where} -> {table} (owner: {owner})", []).append(statement.strip()[:90])
    assert offenders == {}, "the engine writes a table it does not own:\n" + "\n".join(sorted(offenders))


def test_the_engine_still_names_the_tables_it_does_own() -> None:
    """A resolver that found no statements would pass the test above; the engine has to keep writing its own rows."""
    named = {table for _, statement in _statements() for table in OWNED
             if re.search(rf"\b{table}\b", statement, re.IGNORECASE)}
    assert named == set(OWNED), f"the engine stopped naming {sorted(set(OWNED) - named)}"


def test_every_routed_table_has_an_owner_that_exists() -> None:
    """The owner column is not prose: each module it names is in the tree."""
    source = repo_root() / "backend" / "src" / "tracex"
    missing = [owner for owner in ROUTED.values() if not (source / owner).exists()]
    assert missing == [], f"routed tables name owners that do not exist: {missing}"
