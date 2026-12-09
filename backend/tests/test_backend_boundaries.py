"""The backend boundary fitness function (plan phase 1, gate 8).

`count-boundaries.py` counts frontend modules and nothing looked at the backend, so the three parts of this repository
could couple in any direction without a test noticing. This file is that test. It builds the real import graph from the
source tree with the standard library's own parser, classifies every module into one of the three parts the plan names,
and fails on a forbidden edge between them.

The three rules, and the sentence each one keeps true:

* deterministic may not import agents. The deterministic side is the floor the agent side stands on; a rule engine that
  needs a reviewer's contract to answer has stopped being the thing that can run with no model at all.
* agents may not import the driver. The agents return typed answers; the engine decides what to persist. An agent module
  that reaches into the run's bookkeeping is a second engine, which is what `orchestration/units.py` is.
* a feature module may not import the driver. The driver drives features; a feature that imports the driver makes the
  dependency circular the moment the driver is extracted.
* deterministic may not import the driver either. The deterministic side runs with no model and no run around it; a
  catalogue rule that reads the driver's bookkeeping has stopped being runnable on its own, and the driver is the one part
  of the tree that is allowed to change shape in phase 4.

The allowlist below is the set of edges that break a rule today, frozen so that the only way to change it is a visible
edit in review. It may shrink. It may not grow: `ALLOWLIST_SIZE` is pinned, so adding an entry fails two tests at once,
and removing a violation without removing its entry fails the stale-entry test. Every entry is a named defect in the
plan and is fixed by phase 2 or 3, at which point its line here goes.

The graph resolves `from package import submodule` to the submodule as well as to the package, because that is where
this tree's real coupling hides: two of the four entries below are visible only in that form, and a resolver that
stopped at the package name would report two edges where there are four.

Nothing here reads the working tree through git or a package index: the graph is the AST of `backend/src/tracex`, so it
covers a module nobody has imported yet, which is exactly the module that would otherwise drift.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tracex.core.limits import repo_root

SRC = repo_root() / "backend" / "src"
PACKAGE = SRC / "tracex"

#: The three parts, as the plan maps them: the names are the folders today, and phase 3 moves them to the packages the
#: plan names. The prefixes stay readable while the tree moves, which is what makes this test the instrument phase 3 is
#: measured against rather than a list that has to be rewritten with it.
AGENTS = (
    "tracex.intelligence.agents",
    "tracex.intelligence.models",
    "tracex.intelligence.orchestration",
)
DETERMINISTIC = (
    "tracex.deterministic",
    "tracex.deterministic.vocabulary",
    "tracex.modules.risk",
)
DRIVER = (
    "tracex.engine.run",
    "tracex.engine.analysis",
    "tracex.engine.state",
    "tracex.deterministic.dispatch.run_all",
    "tracex.engine.checkpoints",
    "tracex.engine.recovery",
)

RULES = {
    "deterministic->agents": (DETERMINISTIC, AGENTS),
    "deterministic->driver": (DETERMINISTIC, DRIVER),
    "agents->driver": (AGENTS, DRIVER),
    "module->driver": (("tracex.modules",), DRIVER),
}

#: Edges that break a rule today, one line each, with the reason it is there and what removes it.
ALLOWLIST: frozenset[tuple[str, str, str]] = frozenset(
    {
        # The duplicate unit runner: it drives its own pass through the run's tables and imports the run's recovery rules to
        # do it. Phase 3 moves the module unchanged and phase 4 collapses it onto the surviving resume path, which is the
        # commit that removes this edge.
        ("agents->driver", "tracex.intelligence.orchestration.units", "tracex.engine.recovery"),
        # The validation policy reads the reviewer's output contract to evaluate predicates over it. Phase 3 moves the
        # policy to deterministic/adjudicate and the edge follows it there, because the contract has to move with the
        # type rather than with the agent. What ends the edge is ReviewerOutput moving into seam.py, which is phase 4.
        ("deterministic->agents", "tracex.deterministic.adjudicate.validation", "tracex.intelligence.agents.contracts"),
        # The stage vocabulary is the driver's, and the two feature modules that report a run's progress read it from there.
        # Both lines stay through phase 3, which is a correction to the plan rather than an oversight: reaching zero here
        # would mean taking stage queueing out of the scan-creation path, and that is a behaviour change, not a move. The
        # plan moves the driver's SQL behind the services that own those tables in phase 4, so phase 3 closes with these
        # four and phase 4 closes the last two.
        ("module->driver", "tracex.modules.reviews.service", "tracex.engine.state"),
        ("module->driver", "tracex.modules.reviews.status", "tracex.engine.state"),
    }
)

#: Pinned so the allowlist cannot grow by editing a set: raising this number is a decision someone has to defend.
ALLOWLIST_SIZE = 4

#: A resolver that silently stops resolving would make every rule pass, so the graph is checked for size as well.
MINIMUM_MODULES = 150


def _module_name(path: Path) -> str:
    """The dotted name a file would be imported by, from its path under backend/src."""
    return str(path.relative_to(SRC).with_suffix("")).replace("/", ".")


def _imported_names(path: Path, name: str) -> set[str]:
    """Every module name a file's import statements name, with relative imports resolved to absolute ones.

    ``from package import submodule`` names ``package`` and, when ``submodule`` is itself a module in this tree,
    ``package.submodule`` as well: the second is the edge that matters and the first is the one a naive reader sees.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = name.split(".")[: -node.level]
                base = ".".join(parts)
                if node.module:
                    base = f"{base}.{node.module}" if base else node.module
            else:
                base = node.module or ""
            if base:
                found.add(base)
            for alias in node.names:
                if alias.name == "*":
                    continue
                found.add(f"{base}.{alias.name}" if base else alias.name)
    return found


def _module_paths() -> dict[str, Path]:
    return {_module_name(path): path for path in sorted(PACKAGE.rglob("*.py")) if "__pycache__" not in path.parts}


MODULES = _module_paths()


def _is(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == prefix or name.startswith(f"{prefix}.") for prefix in prefixes)


def _violations() -> set[tuple[str, str, str]]:
    """Every (rule, importer, imported) edge in the tree that breaks a rule, whether or not it is allowlisted."""
    found: set[tuple[str, str, str]] = set()
    for importer, path in MODULES.items():
        imported = {name for name in _imported_names(path, importer) if name in MODULES}
        for rule, (sources, forbidden) in RULES.items():
            if not _is(importer, sources):
                continue
            for target in imported:
                # A feature module rule only concerns the feature packages, not the driver importing itself.
                if rule == "module->driver" and _is(importer, DRIVER):
                    continue
                if _is(target, forbidden):
                    found.add((rule, importer, target))
    return found


VIOLATIONS = _violations()


def test_the_graph_covers_the_backend() -> None:
    """A resolver that found nothing would pass every rule below, so the size of the graph is asserted first."""
    assert len(MODULES) >= MINIMUM_MODULES, f"only {len(MODULES)} modules found under {PACKAGE}"
    assert "tracex.engine.run" in MODULES
    assert "tracex.intelligence.orchestration.units" in MODULES


def test_no_new_edge_breaks_a_rule() -> None:
    """The gate: a new deterministic-to-agent, agent-to-driver or feature-to-driver import fails here."""
    new = sorted(VIOLATIONS - ALLOWLIST)
    assert not new, "new boundary violations:\n" + "\n".join(f"  {rule}: {src} -> {dst}" for rule, src, dst in new)


def test_the_allowlist_has_no_stale_entry() -> None:
    """An allowlisted edge that no longer exists must be deleted or renamed, which is how the list only ever shrinks.

    It fires on a rename as well as on a fix: phase 3 moves the importer or the imported module, and the entry that
    still names the old path is stale even though the edge is still there under its new name.
    """
    stale = sorted(ALLOWLIST - VIOLATIONS)
    assert not stale, "allowlisted edges that no longer exist, delete or rename them:\n" + "\n".join(
        f"  {rule}: {src} -> {dst}" for rule, src, dst in stale
    )


def test_the_allowlist_cannot_grow() -> None:
    """The size is pinned, so adding a violation means raising a number in review, not adding a line to a set."""
    assert len(ALLOWLIST) == ALLOWLIST_SIZE, f"ALLOWLIST has {len(ALLOWLIST)} entries, ALLOWLIST_SIZE says {ALLOWLIST_SIZE}"
    assert len(VIOLATIONS) <= ALLOWLIST_SIZE


def test_every_rule_is_named_in_its_own_violation() -> None:
    """Each violation carries the rule it broke, so a failure names the dependency and not only the file."""
    for rule, importer, imported in VIOLATIONS:
        sources, forbidden = RULES[rule]
        assert _is(importer, sources) and _is(imported, forbidden), (rule, importer, imported)
