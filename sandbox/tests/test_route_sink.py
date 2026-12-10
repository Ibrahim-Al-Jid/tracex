"""The route_sink predicate (1.6): what counts as request data reaching a sink, and what it refuses to claim.

Each test is one sentence of the sheet's section 5, written as a source string, so the predicate's boundary is pinned
without a fixture: the boundary is the thing that decides whether a rule may claim a flow, and a rule that claimed more
than the predicate does would be wrong in the direction that matters.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

# The predicate ships inside the analyzer sandbox and is loaded by path, the same way the internal checks are: nothing
# on the backend imports it, and this test runs in the isolation job, which installs pytest and nothing else.
PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "route_sink.py"


def _load():
    spec = importlib.util.spec_from_file_location("tracex_route_sink", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    # Registered before it runs: the module's dataclasses look themselves up in sys.modules while they are created.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
Concept = _module.Concept
reach = _module.reach

CONCEPT = Concept(
    id="test.command-injection",
    weakness_id="WK-900",
    sink_calls=frozenset({"run", "call", "execute"}),
    source_properties=frozenset({"args", "form", "json", "data", "values"}),
    sanitisers=frozenset({"shlex_quote", "escape"}),
)


def _reaches(source: str) -> list[tuple[str, str, int]]:
    return [(r.function, r.sink, r.line) for r in reach(source, CONCEPT)]


def test_a_handler_parameter_reaching_a_sink_is_one_flow() -> None:
    source = """
from flask import request

@app.route("/run")
def handler(command):
    subprocess.run(command, shell=True)
"""
    assert _reaches(source) == [("handler", "run", 6)]


def test_a_request_property_read_reaching_a_sink_is_one_flow() -> None:
    source = """
@app.route("/run")
def handler():
    subprocess.run(request.args["cmd"], shell=True)
"""
    assert _reaches(source) == [("handler", "run", 4)]


def test_a_value_built_from_a_source_is_still_the_source() -> None:
    source = """
@app.post("/run")
def handler():
    command = "ls " + request.form["path"]
    subprocess.run(f"sh -c {command}", shell=True)
"""
    assert _reaches(source) == [("handler", "run", 5)]


def test_a_sanitiser_the_concept_names_breaks_the_flow() -> None:
    source = """
@app.route("/run")
def handler(command):
    subprocess.run(shlex_quote(command), shell=True)
"""
    assert _reaches(source) == []


def test_a_value_that_leaves_the_function_is_not_a_flow() -> None:
    source = """
def helper(value):
    subprocess.run(value, shell=True)

@app.route("/run")
def handler(command):
    helper(command)
"""
    assert _reaches(source) == []


def test_a_module_level_value_is_not_a_flow() -> None:
    source = """
COMMAND = request.args["cmd"]

@app.route("/run")
def handler():
    subprocess.run(COMMAND, shell=True)
"""
    assert _reaches(source) == []


def test_a_function_that_is_not_a_route_handler_is_not_a_source() -> None:
    source = """
def helper(command):
    subprocess.run(command, shell=True)
"""
    assert _reaches(source) == []


def test_an_assignment_after_the_sink_does_not_make_it_a_flow() -> None:
    source = """
@app.route("/run")
def handler():
    subprocess.run(command, shell=True)
    command = request.args["cmd"]
"""
    assert _reaches(source) == []


def test_a_nested_function_body_is_not_the_handler_body() -> None:
    source = """
@app.route("/run")
def handler(command):
    def inner():
        subprocess.run(command, shell=True)
    return inner
"""
    assert _reaches(source) == []


def test_every_flow_is_reported_in_source_order() -> None:
    source = """
@app.route("/run")
def handler(command, other):
    subprocess.run(command, shell=True)
    subprocess.call(other)
"""
    assert _reaches(source) == [("handler", "run", 4), ("handler", "call", 5)]


def test_a_sink_the_concept_does_not_name_is_not_a_flow() -> None:
    source = """
@app.route("/run")
def handler(command):
    print(command)
"""
    assert _reaches(source) == []


def test_source_that_does_not_parse_raises_rather_than_guessing() -> None:
    with pytest.raises(SyntaxError):
        reach("def handler(:\n", CONCEPT)
