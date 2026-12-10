"""The request-to-sink flow checker (1.6, first concept): what it reports on each fixture and what it stays quiet on.

The checker ships inside the analyzer sandbox, so this test loads it by path and needs nothing but pytest. Every
assertion is about a locator: the checker reports where a flow reaches a sink, never what the file says.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

CHECKER = Path(__file__).resolve().parents[1] / "checks" / "flow_checks.py"
TOOL = Path(__file__).resolve().parents[2] / "catalog" / "tools" / "flow-checks.json"
CHECKS = Path(__file__).resolve().parents[2] / "catalog" / "checks"
CAPABILITY = CHECKS / "CAP-WK-041-shell-command-built-string"


def _flow_capabilities() -> tuple[str, ...]:
    """Every capability the flow tool carries, one per concept, discovered so a new concept needs no edit here."""
    return tuple(sorted(entry.name for entry in CHECKS.glob("CAP-*")
                        if (entry / "check.json").is_file()
                        and json.loads((entry / "check.json").read_text())["tool_id"] == "flow-checks"))


FLOW_CAPABILITIES = _flow_capabilities()


def _load():
    # The checker imports the predicate that sits beside it, the way it does inside the sandbox.
    sys.path.insert(0, str(CHECKER.parent))
    spec = importlib.util.spec_from_file_location("tracex_flow_checks", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


checker = _load()


def _scan(kind: str) -> dict:
    return checker.scan(CAPABILITY / "fixtures" / kind)


def test_the_positive_fixture_reports_one_flow_at_the_sink_call() -> None:
    out = _scan("positive")
    assert len(out["results"]) == 1, out["results"]
    result = out["results"][0]
    assert result["check_id"] == "fc.python.shell-command-built-string"
    assert result["path"] == "app.py"
    assert result["function"] == "ping"
    source = (CAPABILITY / "fixtures" / "positive" / "app.py").read_text().splitlines()
    assert source[result["start"] - 1].strip().startswith("return subprocess.run(")


def test_the_clean_fixture_reports_nothing() -> None:
    out = _scan("clean")
    assert out["results"] == []
    assert out["scanned"] == ["app.py"]


def test_the_fixed_fixture_reports_nothing() -> None:
    """The positive with the caller's value quoted for the shell: the finding disappears rather than moving."""
    assert _scan("fixed")["results"] == []


def test_the_near_miss_fixture_reports_nothing() -> None:
    """Three near-misses, all read and all quiet.

    The first is quiet because its command is a call's result and the predicate does not follow call results, so the flow
    dies at the assignment; nothing in the predicate recognises tables, and this fixture does not claim it does. The
    other two are quiet because a function with no route decorator is not a handler.
    """
    out = _scan("near_miss")
    assert out["results"] == []
    assert out["scanned"] == ["app.py", "undecorated_parameter.py", "undecorated_request_property.py"]


def test_the_two_undecorated_near_misses_read_the_same_source_and_sink_the_positive_does() -> None:
    """The evidence for the handler-only rule: same source shape, same sink, no decorator, and nothing reported.

    The parameter case and the request-property case are checked against the positive's own reading of the predicate,
    so the only thing they lack is the route decorator that makes a function a handler.
    """
    positive = (CAPABILITY / "fixtures" / "positive" / "app.py").read_text()
    assert "@route(" in positive
    for name in ("undecorated_parameter.py", "undecorated_request_property.py"):
        source = (CAPABILITY / "fixtures" / "near_miss" / name).read_text()
        assert "@route(" not in source, name
        assert "subprocess.run(command, shell=True" in source, name
    assert 'request.args.get("host", "")' in (
        CAPABILITY / "fixtures" / "near_miss" / "undecorated_request_property.py").read_text()


def test_a_file_that_does_not_parse_is_not_counted_as_read(tmp_path: Path) -> None:
    """A file the checker could not parse was not read, so it is not scanned, and the report is told which file it is.

    Counting it as scanned is the false coverage this guards: the file would publish as reviewed with nothing in it.
    """
    (tmp_path / "broken.py").write_text("def handler(:\n")
    (tmp_path / "read.py").write_text("value = 1\n")
    out = checker.scan(tmp_path)
    assert out["scanned"] == ["read.py"]
    assert out["results"] == []
    assert out["errors"] == [{"type": "PartialParsing", "level": "warn", "path": "/work/src/broken.py"}]


def test_a_tree_that_parses_reports_no_errors(tmp_path: Path) -> None:
    (tmp_path / "read.py").write_text("value = 1\n")
    out = checker.scan(tmp_path)
    assert out["errors"] == [] and out["scanned"] == ["read.py"]


def test_the_concepts_are_exactly_the_rules_the_tool_record_declares() -> None:
    declared = set(json.loads(TOOL.read_text())["builtin_rules"])
    assert {concept.id for concept in (*checker.CONCEPTS, *checker.UPLOAD_CONCEPTS, *checker.FILE_READ_CONCEPTS, *checker.OBJECT_LOADER_CONCEPTS, *checker.AUTHZ_CONCEPTS, *checker.ARCHIVE_CONCEPTS, *checker.CSRF_CONCEPTS, *checker.EXCEPTION_CONCEPTS, *checker.FAIL_OPEN_CONCEPTS, *checker.URL_CONCEPTS)} == declared
    assert json.loads(TOOL.read_text())["builtin_rules"]["fc.python.shell-command-built-string"] == "WK-041"


def test_every_concept_names_the_weakness_its_capability_record_names() -> None:
    """One capability record per concept, and the record, the weakness and the concept agree."""
    records = {}
    for cap_id in FLOW_CAPABILITIES:
        record = json.loads((CHECKS / cap_id / "check.json").read_text())
        assert record["tool_id"] == "flow-checks" and record["tool_version"] == "1"
        records[record["rule_id"]] = record
    assert {concept.id for concept in (*checker.CONCEPTS, *checker.UPLOAD_CONCEPTS, *checker.FILE_READ_CONCEPTS, *checker.OBJECT_LOADER_CONCEPTS, *checker.AUTHZ_CONCEPTS, *checker.ARCHIVE_CONCEPTS, *checker.CSRF_CONCEPTS, *checker.EXCEPTION_CONCEPTS, *checker.FAIL_OPEN_CONCEPTS, *checker.URL_CONCEPTS)} == set(records)
    for concept in (*checker.CONCEPTS, *checker.UPLOAD_CONCEPTS, *checker.FILE_READ_CONCEPTS, *checker.OBJECT_LOADER_CONCEPTS, *checker.AUTHZ_CONCEPTS, *checker.ARCHIVE_CONCEPTS, *checker.CSRF_CONCEPTS, *checker.EXCEPTION_CONCEPTS, *checker.FAIL_OPEN_CONCEPTS, *checker.URL_CONCEPTS):
        record = records[concept.id]
        assert concept.weakness_id == record["weakness_id"], concept.id
        weakness = json.loads((Path(__file__).resolve().parents[2] / "catalog" / "weaknesses"
                               / f"{record['weakness_id']}.json").read_text())
        assert concept.id in weakness["rule_refs"] and record["id"] in weakness["capability_refs"]


# The fixtures are static input to the checker. Nothing in this suite imports or runs them: the proof that they cannot
# execute is read off their source, not obtained by calling them.

FRAMEWORKS = frozenset({"flask", "django", "fastapi", "starlette", "bottle", "tornado", "aiohttp", "sanic", "falcon"})
SINK_CALLS = frozenset({"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
                        "subprocess.Popen", "os.system", "os.popen", "os.execv", "os.execve", "os.spawnv",
                        "commands.getoutput"})


def _dotted(node: ast.expr) -> str:
    """The dotted name a call is made through, or an empty string when it is not a plain name or attribute chain."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


def _fixtures() -> list[tuple[str, ast.Module]]:
    out = []
    for kind in ("positive", "clean", "fixed", "near_miss"):
        for path in sorted((CAPABILITY / "fixtures" / kind).rglob("*.py")):
            out.append((f"{kind}/{path.name}", ast.parse(path.read_text())))
    return out


def _imported_modules(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _called_names(tree: ast.Module) -> set[str]:
    return {_dotted(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}


def test_no_fixture_binds_the_sink_name_to_the_real_module() -> None:
    """Where a fixture calls a sink, the name it calls through is a local object, never the module that spawns.

    A fixture that imported the real module and called it would run a process if anything ever called the function.
    Each one instead binds the sink name to a locally defined object whose only statement is a recording append.
    """
    for label, tree in _fixtures():
        calls = _called_names(tree)
        assert "subprocess" not in _imported_modules(tree), label
        assert not any(name.startswith(("os.", "commands.")) for name in calls), label
        sinks = {name for name in calls if name in SINK_CALLS}
        if not sinks:
            assert "subprocess" not in {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}, label
            continue
        assert sinks == {"subprocess.run"}, (label, sinks)
        bindings = [node for node in tree.body
                    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "subprocess"]
        assert len(bindings) == 1, label
        value = bindings[0].value
        assert isinstance(value, ast.Call) and _dotted(value.func) == "_InertSubprocess", label
        assert value.args == [] and value.keywords == [], label
        assert "_InertSubprocess" in {node.name for node in tree.body if isinstance(node, ast.ClassDef)}, label


def test_the_inert_sink_records_the_call_and_does_nothing_else() -> None:
    """The object the sink name is bound to has one method, and that method only appends to a list."""
    for label, tree in _fixtures():
        if "subprocess.run" not in _called_names(tree):
            continue
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_InertSubprocess")
        assert [node.name for node in cls.body if isinstance(node, ast.FunctionDef)] == ["__init__", "run"], label
        run = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "run")
        assert not [node for node in ast.walk(run) if isinstance(node, (ast.Import, ast.ImportFrom))], label
        assert not [node for node in ast.walk(run) if isinstance(node, (ast.Global, ast.Nonlocal))], label
        calls = [node for node in ast.walk(run) if isinstance(node, ast.Call)]
        assert len(calls) == 1, (label, len(calls))
        call = calls[0]
        assert isinstance(call.func, ast.Attribute) and call.func.attr == "append", label
        assert isinstance(call.func.value, ast.Attribute) and call.func.value.attr == "calls", label


def test_no_fixture_instantiates_an_app_object_or_registers_a_route_at_runtime() -> None:
    """No fixture imports a framework, builds an app, or registers a route into anything that exists.

    The decorator the fixtures use is defined in the file and is a pass-through: its body returns the function it is
    given and calls nothing, so applying it at import time registers nothing anywhere. The two undecorated near-misses
    carry no decorator at all, which is the point of them.
    """
    for label, tree in _fixtures():
        assert not (_imported_modules(tree) & FRAMEWORKS), label
        calls = _called_names(tree)
        assert not calls & {"Flask", "FastAPI", "app.run", "run_app", "add_url_rule", "url_map", "Blueprint"}, label
        decorators = {_dotted(dec.func if isinstance(dec, ast.Call) else dec)
                      for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                      for dec in node.decorator_list}
        assert decorators <= {"route"}, (label, decorators)
        route = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "route"]
        if not decorators:
            assert route == [], label
            continue
        assert len(route) == 1, label
        body = route[0].body
        assert len(body) == 2, label
        assert isinstance(body[0], ast.FunctionDef) and body[0].name == "register", label
        assert isinstance(body[1], ast.Return) and isinstance(body[1].value, ast.Name), label
        assert not [node for node in ast.walk(route[0]) if isinstance(node, ast.Call)], label


def test_nothing_in_this_suite_imports_or_runs_a_fixture_module() -> None:
    """The only module this file loads by path is the checker. No fixture is imported, executed or named as a module."""
    tree = ast.parse(Path(__file__).read_text())
    loaders = {"exec_module", "import_module", "spec_from_file_location", "load_module", "run_module"}
    found = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and _dotted(node.func).split(".")[-1] in loaders]
    assert found, "the checker itself is still loaded by path, so this test is not vacuous"
    load = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_load")
    segment = ast.get_source_segment(Path(__file__).read_text(), load) or ""
    assert "CHECKER" in segment and "fixtures" not in segment and "CAP-WK" not in segment, segment
    for node in found:
        assert not any("fixtures" in ast.unparse(arg) or "CAP-WK" in ast.unparse(arg) for arg in node.args), node
    assert not [name for name in sys.modules if name.startswith(("fixture", "tracex_fixture"))]


def test_two_concepts_read_one_tree_and_each_reports_its_own_flows(tmp_path: Path) -> None:
    """The concepts are independent: parsing once and running both over that tree changes no result for either."""
    (tmp_path / "app.py").write_text(
        "import os\n\n"
        "@app.route(\"/a\")\n"
        "def handler():\n"
        "    os.system(request.form[\"cmd\"])\n"
        "    subprocess.run(\"ping \" + request.args[\"host\"], shell=True)\n")
    shell = checker.CONCEPTS[0]
    other = checker.Concept(id="fc.python.other-sink", weakness_id="WK-900",
                            sink_calls=frozenset({"os.system"}),
                            source_properties=frozenset({"form"}))
    both = checker.scan(tmp_path, (shell, other))
    # Both concepts read the same tree: the shell concept names os.system as a sink too, so line 5 is each concept's.
    assert sorted((r["check_id"], r["start"]) for r in both["results"]) == [
        ("fc.python.other-sink", 5), ("fc.python.shell-command-built-string", 5),
        ("fc.python.shell-command-built-string", 6)]
    assert checker.scan(tmp_path, (shell,))["results"] == [r for r in both["results"]
                                                          if r["check_id"] == shell.id]


def _only_appends(body: ast.AST) -> bool:
    """True when every call in this body is an append, so the definition records and does nothing else."""
    calls = [node for node in ast.walk(body) if isinstance(node, ast.Call)]
    return all(isinstance(call.func, ast.Attribute) and call.func.attr == "append" for call in calls)


def _inertly_bound_names(tree: ast.Module) -> set[str]:
    """Every sink name this fixture binds to something that only records: a function, an instance, or a method on one.

    A module-level function whose body only appends, a module-level name assigned an instance of a locally defined class,
    and each method of such a class other than ``__init__``, all count. The point is that calling the name cannot do
    anything but append to a list.
    """
    names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef) and _only_appends(node)}
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name):
            continue
        if not isinstance(node.value, ast.Call) or not isinstance(node.value.func, ast.Name):
            continue
        cls = classes.get(node.value.func.id)
        if cls is None:
            continue
        names.add(node.targets[0].id)
        names |= {method.name for method in cls.body
                  if isinstance(method, ast.FunctionDef) and method.name != "__init__" and _only_appends(method)}
    return names


@pytest.mark.parametrize("cap_id", FLOW_CAPABILITIES)
def test_each_flow_capability_reports_exactly_the_flows_it_claims(cap_id: str) -> None:
    """One finding on each file of the positive tree, none on the fixed, the near-miss or the clean tree, per concept.

    The positive tree may hold more than one file, because a concept can have more than one shape that reports - the
    outbound-URL concept has the unchecked URL and the scheme-only check beside it - and every one of them has to report.
    """
    fixtures = CHECKS / cap_id / "fixtures"
    positive = checker.scan(fixtures / "positive")
    assert sorted(result["path"] for result in positive["results"]) == \
        sorted(path.name for path in (fixtures / "positive").glob("*.py")), (cap_id, positive["results"])
    assert positive["errors"] == []
    assert checker.scan(fixtures / "fixed")["results"] == [], cap_id
    assert checker.scan(fixtures / "near_miss")["results"] == [], cap_id
    assert checker.scan(fixtures / "clean")["results"] == [], cap_id


@pytest.mark.parametrize("cap_id", FLOW_CAPABILITIES)
def test_every_flow_fixture_is_static_and_cannot_execute(cap_id: str) -> None:
    """No fixture imports what could run or open something, and every sink it calls is a locally bound inert object."""
    fixtures = CHECKS / cap_id / "fixtures"
    rule = json.loads((CHECKS / cap_id / "check.json").read_text())["rule_id"]
    concept = next(c for c in (*checker.CONCEPTS, *checker.UPLOAD_CONCEPTS, *checker.FILE_READ_CONCEPTS, *checker.OBJECT_LOADER_CONCEPTS, *checker.AUTHZ_CONCEPTS, *checker.ARCHIVE_CONCEPTS, *checker.CSRF_CONCEPTS, *checker.EXCEPTION_CONCEPTS, *checker.FAIL_OPEN_CONCEPTS, *checker.URL_CONCEPTS) if c.id == rule)
    sink_roots = {name.split(".")[0]
                  for name in (*getattr(concept, "sink_calls", ()), *getattr(concept, "save_calls", ()),
                         *getattr(concept, "read_calls", ()), *getattr(concept, "load_calls", ()),
                         *getattr(concept, "action_calls", ()))}
    assert sink_roots
    for path in sorted(fixtures.rglob("*.py")):
        tree = ast.parse(path.read_text())
        imported = _imported_modules(tree)
        assert not (imported & (sink_roots | {"builtins"})), (path, imported)
        inert = _inertly_bound_names(tree)
        for root in sorted({name.split(".")[0] for name in _called_names(tree)} & sink_roots):
            assert root in inert, (path, root)
