"""The backend boundary fitness function, written from the import graph the tree actually has (plan phase 1, gate 8).

`count-boundaries.py` counts frontend modules and nothing looked at the backend, so the layers of this repository could
couple in any direction without a test noticing. This file is that test. It parses `backend/src/tracex` with the
standard library's parser, puts every module in one layer, and fails on an edge a layer is not allowed to make.

The layers, bottom to top, and the sentence each rule keeps true:

* `core` imports nothing of ours. It is the leaf every other layer may reach, so it may not reach back.
* `seam` imports `core` and nothing else of ours. Both the agent side and the engine import it, so it may import
  neither of them; the rule is what keeps it usable from both.
* `security` sits between `infrastructure` and `modules`: it may use `infrastructure` and `core`, and `modules` may use
  it. It may not import `modules`, so an authorization matrix cannot come to depend on a feature.
* `infrastructure` may use `core` and `security`; a lease, a queue or a store knows nothing about a review.
* `deterministic` may use `core`, `seam`, `security` and `infrastructure`. It may not import `agents`: a rule engine
  that needs a reviewer's contract has stopped being the thing that runs with no model at all. `tracex.modules.risk`
  is inside this layer by code rather than by folder, because the risk policy is the deterministic side's own arithmetic
  that happens to be filed under a feature package.
* `modules` may use `core`, `seam`, `deterministic`, `security` and `infrastructure`. A feature may not import the agent
  side (the model layer is reached through the seam) and may not import the engine (the driver drives features). This
  rule holds with no exception.
* `agents` may use `core`, `seam`, `deterministic`, `security` and `infrastructure`, and may not import the engine or a
  feature module. The agents return typed answers; the engine decides what is persisted.
* `engine` may use every layer below it, and `agents` only through the seam. The edges it makes into the agent side
  today are counted and pinned, one pair at a time, in `COUNT_B`.
* `api`, `bootstrap` and `worker` are the edge: they compose the others, and no layer may import them. That is a
  consequence of the rules above rather than a rule of its own, because none of them appears in a layer's allowlist.

Count A is zero for `core`, `seam`, `security` and `infrastructure`: those rules hold with no exception. The other three
rules have exceptions, and each one is a line in `COUNT_B` naming the importer, the imported module, why it is there and
what removes it. `COUNT_B` is pinned by size per rule, so it may shrink and may not grow; a test fails if an entry names
an edge that no longer exists, and another fails if the graph holds an edge no entry names. The numbers in it are the
AST walk's, measured on this tree, not estimates: 16 pairs across 4 files for the engine's reach into the agents, 0 for
the features' reach into the agents, 3 for the agents' reach into the features, 0 for the deterministic side's reach
into the features. The features' rule was five exceptions until the connection shapes moved to core; it holds with no
exception now, and `test_no_feature_module_reaches_into_the_model_layer` keeps it that way.

Nothing here reads the tree through git or a package index: the graph is the AST of `backend/src/tracex`, so it covers a
module nobody has imported yet, which is exactly the module that would otherwise drift.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from tracex.core.limits import repo_root

SRC = repo_root() / "backend" / "src"
PACKAGE = SRC / "tracex"

#: One entry per layer: the module prefixes it contains. `tracex.modules.risk` is listed under deterministic too, which
#: is how a package is placed by code rather than by folder.
LAYERS: dict[str, tuple[str, ...]] = {
    "core": ("tracex.core",),
    "seam": ("tracex.seam",),
    "security": ("tracex.security",),
    "infrastructure": ("tracex.infrastructure",),
    "deterministic": ("tracex.deterministic", "tracex.modules.risk"),
    "modules": ("tracex.modules",),
    "agents": ("tracex.agents",),
    "engine": ("tracex.engine",),
    "edge": ("tracex.api", "tracex.bootstrap", "tracex.worker"),
}

#: The driver, as a set of modules rather than a folder: the engine package and the tool dispatcher, which runs a
#: job's tools and is the engine's own work filed under the deterministic side. A layer below may not import any of it.
DRIVER = ("tracex.engine", "tracex.deterministic.dispatch.run_all")

#: What each layer may import. The engine is the only layer allowed to reach the agent side, and that reach is pinned
#: in `COUNT_B` rather than allowed: the rule below still reports every such edge.
ALLOWED: dict[str, tuple[str, ...]] = {
    "core": ("tracex.core",),
    "seam": ("tracex.seam", "tracex.core"),
    "security": ("tracex.security", "tracex.infrastructure", "tracex.core"),
    "infrastructure": ("tracex.infrastructure", "tracex.security", "tracex.core"),
    "deterministic": ("tracex.deterministic", "tracex.modules.risk", "tracex.seam", "tracex.security",
                      "tracex.infrastructure", "tracex.core"),
    "modules": ("tracex.modules", "tracex.seam", "tracex.deterministic", "tracex.modules.risk", "tracex.security",
                "tracex.infrastructure", "tracex.core"),
    "agents": ("tracex.agents", "tracex.seam", "tracex.deterministic", "tracex.modules.risk", "tracex.security",
               "tracex.infrastructure", "tracex.core"),
    # The engine may use every layer below it. `tracex.agents` is deliberately absent: the engine reaches the agent
    # side only through the seam, so each edge it makes there is reported and pinned in COUNT_B rather than allowed.
    "engine": ("tracex.engine", "tracex.modules", "tracex.seam", "tracex.deterministic", "tracex.modules.risk",
               "tracex.security", "tracex.infrastructure", "tracex.core"),
}

#: The rules that hold with no exception, which is what "Count A is zero" means.
COUNT_A_RULES = ("core->ours", "seam->ours", "security->ours", "infrastructure->ours")

#: Edges a rule reports today, each with the reason it is there and what removes it. Pinned by size per rule below.
COUNT_B: dict[tuple[str, str, str], tuple[str, str]] = {
    # The engine's reach into the agent side. Each of these is a call the engine makes to run model work directly
    # instead of through the seam; the seam work is what removes them, one call site at a time.
    ("engine->agents", "tracex.engine.run", "tracex.agents.models.budget"):
        ("the review budget is built and restored by the driver", "the budget behind the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.context"):
        ("the specialist stage builds the agent's context", "build_context on the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.lead"):
        ("the specialist stage asks the lead which tasks to plan", "plan_tasks on the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.models.budget"):
        ("the specialist stage passes the shared budget", "the budget behind the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.profiles"):
        ("the specialist stage loads the profiles it runs", "load_profiles on the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.runtime"):
        ("the specialist stage runs the agent tasks", "run_task on the seam"),
    ("engine->agents", "tracex.engine.stages.specialist", "tracex.agents.tasks"):
        ("the specialist stage reads the task types it dispatches", "run_task on the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.context"):
        ("the validation stage builds the reviewer's context", "build_context on the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.lead"):
        ("the validation stage asks the lead which reviews to plan", "plan_tasks on the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.models.budget"):
        ("the validation stage passes the shared budget", "the budget behind the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.profiles"):
        ("the validation stage loads the reviewer profile", "load_profiles on the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.runtime"):
        ("the validation stage runs the reviewer", "run_task on the seam"),
    ("engine->agents", "tracex.engine.stages.validation", "tracex.agents.tasks"):
        ("the validation stage reads the task types it dispatches", "run_task on the seam"),
    ("engine->agents", "tracex.engine.state", "tracex.agents.contracts"):
        ("the engine stores what the agents answered", "the seam's own contract types"),
    ("engine->agents", "tracex.engine.state", "tracex.agents.models.budget"):
        ("the engine restores the budget it stored", "the budget behind the seam"),
    ("engine->agents", "tracex.engine.state", "tracex.agents.runtime"):
        ("the engine reads the agent run's outcome type", "the seam's own contract types"),
    # The agents' reach into the features: the snapshot and index the agents read are built by feature packages.
    ("agents->modules", "tracex.agents.context", "tracex.modules.code_intelligence.model"):
        ("the context builder reads the code model", "a code model type in core"),
    ("agents->modules", "tracex.agents.models.scope", "tracex.modules.code_intelligence.indexer"):
        ("the scope planner reads the index", "an index type in core"),
    ("agents->modules", "tracex.agents.models.wiring", "tracex.modules.model_connections.verification"):
        ("the agent wiring verifies a connection", "a gateway factory in bootstrap"),
    # The deterministic side's reach into the features. `modules.risk.signals` is not one of these: it is the
    # deterministic layer's own arithmetic by code, and the allowlist above says so.
}

#: Pinned sizes, one per rule, so an exception cannot be added by editing a set: the number is what review reads.
#:
#: The engine-to-agents entry is 16 and that is the number to keep. The plan wrote 20, and the measurement before the
#: model types moved was 18; the ten names in `tracex.core.model_contracts` took two of those pairs with them, because
#: `engine/state.py` and `engine/stages/specialist.py` read `StaticFallback` from the agent side and read it from core
#: now. A number the instrument reproduces beats a number the plan wrote, so the pin follows the walk.
COUNT_B_SIZE = {"engine->agents": 16, "modules->agents": 0, "agents->modules": 3, "deterministic->modules": 0}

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


def _layer_of(name: str) -> str | None:
    """The layer a module belongs to. `tracex.modules.risk` is in two lists, and the narrower one wins."""
    for layer in ("core", "seam", "security", "infrastructure", "deterministic", "agents", "modules", "engine", "edge"):
        if _is(name, LAYERS[layer]):
            if layer == "modules" and _is(name, LAYERS["deterministic"]):
                continue  # tracex.modules.risk is the deterministic side by code
            return layer
    return None


def _violations() -> set[tuple[str, str, str]]:
    """Every (rule, importer, imported) edge in the tree that breaks a rule, whether or not it is named in COUNT_B."""
    found: set[tuple[str, str, str]] = set()
    for importer, path in MODULES.items():
        layer = _layer_of(importer)
        if layer is None or layer == "edge":
            continue
        allowed = ALLOWED[layer]
        for target in _imported_names(path, importer):
            if target not in MODULES or _layer_of(target) == layer:
                continue
            if _is(target, allowed):
                continue
            found.add((f"{layer}->{_layer_of(target)}", importer, target))
        for target in _imported_names(path, importer):
            if target in MODULES and _is(target, DRIVER) and layer != "engine" and not _is(importer, DRIVER):
                found.add((f"{layer}->driver", importer, target))
    return found


VIOLATIONS = _violations()


def test_the_graph_covers_the_backend() -> None:
    """A resolver that found nothing would pass every rule below, so the size of the graph is asserted first."""
    assert len(MODULES) >= MINIMUM_MODULES, f"only {len(MODULES)} modules found under {PACKAGE}"
    assert "tracex.core.model_contracts" in MODULES
    assert "tracex.engine.run" in MODULES
    assert "tracex.seam" in MODULES


def test_count_a_is_zero_for_the_layers_that_hold_without_exception() -> None:
    """core, seam, security and infrastructure make no forbidden edge at all, which is the number Count A counts."""
    broke = sorted(edge for edge in VIOLATIONS if edge[0] in COUNT_A_RULES)
    assert not broke, "a layer that holds with no exception made a forbidden edge:\n" + "\n".join(
        f"  {rule}: {src} -> {dst}" for rule, src, dst in broke)


def test_every_remaining_edge_is_named_in_count_b() -> None:
    """No edge is left unnamed: an exception is a line someone wrote, not an omission nobody noticed."""
    unnamed = sorted(VIOLATIONS - set(COUNT_B))
    assert not unnamed, "forbidden edges with no COUNT_B entry:\n" + "\n".join(
        f"  {rule}: {src} -> {dst}" for rule, src, dst in unnamed)


def test_no_count_b_entry_is_stale() -> None:
    """An entry whose edge is gone must be deleted, which is how COUNT_B only ever shrinks."""
    stale = sorted(set(COUNT_B) - VIOLATIONS)
    assert not stale, "COUNT_B entries whose edge no longer exists, delete them:\n" + "\n".join(
        f"  {rule}: {src} -> {dst}" for rule, src, dst in stale)


def test_no_deterministic_module_reaches_into_a_feature() -> None:
    """The deterministic side imports no feature package, with no exceptions left: the rule it states holds as written.

    The one exception was `is_lockfile`, read by the tool runner out of `modules.dependencies.lockfiles`. The predicate
    is arithmetic over the ecosystem vocabulary and that vocabulary is already below the deterministic side, so it lives
    in `tracex.deterministic.vocabulary` now and the feature package imports it from there.
    """
    broke = sorted(edge for edge in VIOLATIONS if edge[0] == "deterministic->modules")
    assert not broke, "a deterministic module imports a feature package:\n" + "\n".join(
        f"  {src} -> {dst}" for _rule, src, dst in broke)


def test_the_snapshot_shapes_are_reachable_without_a_feature_package() -> None:
    """No layer imports the ingestion package for a snapshot type: the shapes are in core, and every layer may reach them.

    Three of the pinned exceptions were this: the context builder, the scope planner and the deterministic plan imported
    `modules.ingestion.snapshot` for `Snapshot` and `SnapshotFile`. They are in `tracex.core.snapshot` now, so the four
    packages that name a snapshot - ingestion, engine, deterministic and agents - reach one leaf instead of one feature.
    """
    broke = sorted(edge for edge in VIOLATIONS if edge[2] == "tracex.modules.ingestion.snapshot")
    assert not broke, "a layer imports the ingestion package for a snapshot type:\n" + "\n".join(
        f"  {src} -> {dst}" for _rule, src, dst in broke)
    assert "tracex.core.snapshot" in MODULES
    shapes = _imported_names(MODULES["tracex.core.snapshot"], "tracex.core.snapshot")
    assert not {name for name in shapes if name.startswith("tracex.")} - {"tracex.core"}, "core is a leaf"


def test_no_feature_module_reaches_into_the_model_layer() -> None:
    """A feature package imports no agent module, with no exceptions left: a COUNT_B edit cannot satisfy this one.

    The five exceptions this rule used to carry were the model connection shapes - the connection, the usage record and
    the verification result - read by the module that stores them and by the routes that show them. They are in
    `tracex.core.model_connections` now, which is a leaf, so both sides reach them without reaching each other.
    """
    broke = sorted(edge for edge in VIOLATIONS if edge[0] == "modules->agents")
    assert not broke, "a feature module imports the model layer:\n" + "\n".join(
        f"  {src} -> {dst}" for _rule, src, dst in broke)


def test_count_b_is_pinned_by_size_and_cannot_grow() -> None:
    """The size of each rule's exception list is a number in this file, so adding one is a decision, not an edit."""
    sizes = {rule: sum(1 for edge in COUNT_B if edge[0] == rule) for rule in COUNT_B_SIZE}
    assert sizes == COUNT_B_SIZE, f"COUNT_B sizes are {sizes}, pinned at {COUNT_B_SIZE}"
    measured = {rule: sum(1 for edge in VIOLATIONS if edge[0] == rule) for rule in COUNT_B_SIZE}
    assert measured == COUNT_B_SIZE, f"the tree's violations are {measured}, pinned at {COUNT_B_SIZE}"


def test_every_count_b_entry_names_its_reason_and_what_removes_it() -> None:
    """An exception without a stated reason and a stated fix is a permanent one nobody agreed to."""
    for edge, (why, removes) in COUNT_B.items():
        assert why.strip() and removes.strip(), edge


#: The package root holds the version string and nothing else, so it is in no layer: every layer's rule is about code
#: that can import something.
NO_LAYER = ("tracex.__init__",)


def test_every_module_is_in_exactly_one_layer() -> None:
    """A module in no layer is a module no rule covers, which is how a fresh `engine/units.py` stayed invisible."""
    unplaced = sorted(name for name in MODULES if name not in NO_LAYER and _layer_of(name) is None)
    assert not unplaced, f"modules in no layer, place them in LAYERS: {unplaced}"
    doubled = sorted(name for name in MODULES if sum(1 for layer in LAYERS if _is(name, LAYERS[layer])) > 1)
    risk = sorted(name for name in doubled if _is(name, ("tracex.modules.risk",)))
    assert risk == doubled, (
        f"modules in more than one layer: {doubled}; the only package allowed to sit in two is tracex.modules.risk, "
        "which the deterministic layer claims by code")
    empty = sorted(layer for layer, prefixes in LAYERS.items() if not any(_is(name, prefixes) for name in MODULES))
    assert not empty, f"layers with no module, the rule would pass without covering anything: {empty}"


def test_no_layer_below_the_engine_imports_the_driver() -> None:
    """The driver is every module under tracex.engine plus the tool dispatcher, and nothing below it may import it."""
    broke = sorted(edge for edge in VIOLATIONS if edge[0].endswith("->driver"))
    assert not broke, "a layer below the engine imports the driver:\n" + "\n".join(
        f"  {rule}: {src} -> {dst}" for rule, src, dst in broke)


def test_the_seam_is_usable_from_both_sides() -> None:
    """The seam imports core and the standard library only, which is what lets both sides import it."""
    imported = _imported_names(MODULES["tracex.seam"], "tracex.seam")
    ours = {name for name in imported if name.startswith("tracex.")}
    assert ours and all(_is(name, ("tracex.core",)) for name in ours), sorted(ours)


# --- the persistence rule: the engine writes every row, the agents write none --------------------------------------

#: A write is an SQL statement that changes rows. The pattern reads the statement's own opening words, so a sentence in
#: a docstring or an error message that happens to say "update the profile" is not a write.
WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_][a-z0-9_]*)\s*(?:\(|SET\b|VALUES\b|WHERE\b)",
                   re.IGNORECASE)

#: The one place the agent side writes, and the two tables it writes: the review's own model accounting. Everything
#: else in the database belongs to the engine, which is the rule the seam's docstring states. Pinned so it cannot grow.
AGENT_WRITES = {("tracex.agents.models.budget", "review_budgets"), ("tracex.agents.models.budget", "model_requests")}


def _written_tables(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    tables: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            tables.update(match.group(1).lower() for match in WRITE.finditer(node.value))
    return tables


def test_the_agents_write_only_the_model_accounting_and_the_seam_writes_nothing() -> None:
    """The rule the seam states: the engine writes every row and the agents write none, except the two pinned tables."""
    found = {(name, table) for name, path in MODULES.items()
             if _layer_of(name) == "agents" for table in _written_tables(path)}
    assert found == AGENT_WRITES, (f"the agent side writes {sorted(found)}, pinned at {sorted(AGENT_WRITES)}")
    assert not _written_tables(MODULES["tracex.seam"]), "the seam issues a write"


# --- the duplicate rule: one plain sha256 helper, not one per package ----------------------------------------------

#: A plain-bytes sha256 helper: a single return of a hash of the argument, no salt, no encoding, no streaming. Two of
#: these is a duplicate, and the cache and the object store each had one until they were made to share the store's.
PLAIN_SHA = re.compile(r"^\s*return hashlib\.sha256\([a-z_][a-z0-9_]*\)\.hexdigest\(\)\s*$")


def _plain_sha_helpers() -> set[str]:
    """Every module that defines a plain-bytes sha256 helper."""
    found: set[str] = set()
    for name, path in MODULES.items():
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source, filename=str(path))):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if len(node.body) != 1 or not isinstance(node.body[0], ast.Return):
                continue
            segment = ast.get_source_segment(source, node.body[0])
            if segment and PLAIN_SHA.match(segment):
                found.add(name)
    return found


def test_the_tree_defines_the_plain_sha256_helper_once() -> None:
    """One implementation of the plain-bytes digest, so the cache key and the stored object's digest cannot drift."""
    helpers = _plain_sha_helpers()
    assert helpers == {"tracex.infrastructure.storage.checksums"}, (
        f"plain sha256 helpers are defined in {sorted(helpers)}; there is one, in "
        "tracex.infrastructure.storage.checksums, and every caller imports it")


# --- the connection rule: one engine factory, so every pooled connection carries the bounds -------------------------

#: The one module that may build an engine. Every other caller gets its engine from ``make_engine``, which is what puts
#: the statement and idle-in-transaction bounds on every connection (ADR-035).
ENGINE_FACTORY = "tracex.infrastructure.database.session"


def _engine_callers() -> set[str]:
    """Every module that calls ``create_engine`` itself."""
    callers: set[str] = set()
    for name, path in MODULES.items():
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source, filename=str(path))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "create_engine":
                callers.add(name)
    return callers


def test_only_the_session_module_builds_an_engine() -> None:
    """A second call site would open connections without the statement bound, and no other test would notice."""
    callers = _engine_callers()
    assert callers == {ENGINE_FACTORY}, (
        f"engines are built in {sorted(callers)}; every engine comes from {ENGINE_FACTORY}.make_engine, "
        "which is where the statement and idle-in-transaction bounds are applied")
