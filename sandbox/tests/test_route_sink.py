"""The route_sink predicate (1.6): what counts as request data reaching a sink, and what it refuses to claim.

Each test is one sentence of the sheet's section 5, written as a source string, so the predicate's boundary is pinned
without a fixture: the boundary is the thing that decides whether a rule may claim a flow, and a rule that claimed more
than the predicate does would be wrong in the direction that matters.
"""

from __future__ import annotations

import ast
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
reach_in_tree = _module.reach_in_tree

CONCEPT = Concept(
    id="test.command-injection",
    weakness_id="WK-900",
    sink_calls=frozenset({"run", "call", "execute"}),
    source_properties=frozenset({"args", "form", "json", "data", "values"}),
    sanitisers=frozenset({"shlex_quote", "shlex.quote", "escape"}),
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


def test_a_value_inside_a_container_is_still_the_source() -> None:
    source = """
@app.route("/run")
def handler():
    subprocess.run(["ping", "-c", "1", request.args["host"]], shell=False)
"""
    assert _reaches(source) == [("handler", "run", 4)]


def test_a_container_across_a_function_boundary_is_not_followed() -> None:
    """The container reaches the sink in another function, and the predicate follows nothing across a call."""
    source = """
@app.route("/run")
def handler():
    argv = ["ping", request.args["host"]]
    return send(argv)

def send(argv):
    subprocess.run(argv, shell=True)
"""
    assert _reaches(source) == []


def test_a_container_returned_by_a_call_is_not_followed() -> None:
    """The assigned value is a call's result. Call results are not followed, so the flow dies at the assignment."""
    source = """
@app.route("/run")
def handler():
    argv = build()
    subprocess.run(argv, shell=True)

def build():
    return ["ping", request.args["host"]]
"""
    assert _reaches(source) == []


def test_a_module_level_container_is_not_followed() -> None:
    """A container built outside the handler is a module-level name, and those are not sources."""
    source = """
ARGV = ["ping", "-c", "1", request.args["host"]]

@app.route("/run")
def handler():
    subprocess.run(ARGV, shell=True)
"""
    assert _reaches(source) == []


def test_a_container_held_on_a_class_field_is_not_followed() -> None:
    """The container is assigned to an attribute, not a local name, and attributes are not followed."""
    source = """
@app.route("/run")
def handler():
    self.argv = ["ping", request.args["host"]]
    subprocess.run(self.argv, shell=True)
"""
    assert _reaches(source) == []


def test_a_container_a_closure_reads_is_not_followed() -> None:
    """The sink is inside a nested function. Only the handler's own body is read, so the closure is not a flow."""
    source = """
@app.route("/run")
def handler():
    argv = ["ping", request.args["host"]]
    def send():
        subprocess.run(argv, shell=True)
    return send
"""
    assert _reaches(source) == []


def test_a_sanitiser_inside_a_container_still_cleans_the_value() -> None:
    """The container carries the value, and the sanitiser applied to it inside the container still breaks the flow."""
    source = """
import shlex

@app.route("/run")
def handler():
    subprocess.run(["ping", shlex.quote(request.args["host"])], shell=True)
"""
    assert _reaches(source) == []


def test_a_sanitiser_named_dotted_breaks_the_flow_and_a_lookalike_does_not() -> None:
    """``shlex.quote`` cleans a shell argument; ``urllib.parse.quote`` percent-encodes a URL and cleans nothing here.

    Both answer to the bare name ``quote``, which is why a concept may name a sanitiser by its dotted name: written
    with bare names, the URL encoder would silence the shell concept, and that is a false negative in the direction
    that matters.
    """
    sanitised = """
import shlex

@app.route("/run")
def handler():
    subprocess.run("ping " + shlex.quote(request.args["host"]), shell=True)
"""
    assert _reaches(sanitised) == []
    lookalike = """
from urllib.parse import quote

@app.route("/run")
def handler():
    subprocess.run("ping " + quote(request.args["host"]), shell=True)
"""
    assert _reaches(lookalike) == [("handler", "run", 6)]


def test_a_request_property_read_through_get_is_a_source() -> None:
    """``request.args.get("x")`` is the dominant idiom, and it reads the property the concept names."""
    source = """
@app.route("/run")
def handler():
    command = "ping -c 1 " + request.args.get("host", "")
    subprocess.run(command, shell=True)
"""
    assert _reaches(source) == [("handler", "run", 5)]


def test_a_request_property_read_through_another_method_is_not_a_source() -> None:
    """Only ``get`` is read as a source: ``getlist`` and ``to_dict`` are calls the predicate does not follow."""
    getlist = """
@app.route("/run")
def handler():
    subprocess.run("ping -c 1 " + request.args.getlist("host")[0], shell=True)
"""
    assert _reaches(getlist) == []
    to_dict = """
@app.route("/run")
def handler():
    subprocess.run("ping -c 1 " + request.args.to_dict()["host"], shell=True)
"""
    assert _reaches(to_dict) == []


def test_a_from_imported_sanitiser_is_the_sanitiser_it_names() -> None:
    """``from shlex import quote`` then ``quote(value)`` cleans the value exactly as ``shlex.quote`` does.

    Written the other way round this was a false positive: the bare name is not the concept's sanitiser, so a value that
    had been quoted for the shell was reported as a flow.
    """
    source = """
from shlex import quote

@app.route("/run")
def handler():
    subprocess.run("ping " + quote(request.args["host"]), shell=True)
"""
    assert _reaches(source) == []


def test_a_from_imported_sink_is_the_sink_it_names() -> None:
    """``from subprocess import run`` then ``run(command)`` is ``subprocess.run``, not an unknown call.

    Written the other way round this was a false negative: the sink was never a sink, so the flow was never reported.
    """
    source = """
from subprocess import run

@app.route("/run")
def handler():
    command = "ping -c 1 " + request.args["host"]
    run(command, shell=True)
"""
    assert _reaches(source) == [("handler", "run", 7)]


def test_an_import_alias_resolves_to_the_name_it_stands_for() -> None:
    """``as`` changes the local name, not the meaning: both the aliased sink and the aliased sanitiser behave."""
    aliased_sink = """
import subprocess as sp

@app.route("/run")
def handler():
    sp.run(request.args["cmd"], shell=True)
"""
    assert _reaches(aliased_sink) == [("handler", "run", 6)]
    aliased_sanitiser = """
from shlex import quote as shell_quote

@app.route("/run")
def handler():
    subprocess.run("ping " + shell_quote(request.args["host"]), shell=True)
"""
    assert _reaches(aliased_sanitiser) == []


def test_a_from_imported_lookalike_is_not_a_sanitiser() -> None:
    """Resolving a name is not matching loosely: ``urllib.parse.quote`` is still not a shell sanitiser."""
    source = """
from urllib.parse import quote

@app.route("/run")
def handler():
    subprocess.run("ping " + quote(request.args["host"]), shell=True)
"""
    assert _reaches(source) == [("handler", "run", 6)]


def test_a_name_the_file_does_not_import_is_not_resolved_by_guesswork() -> None:
    """``quote`` with no import at all is not ``shlex.quote``: the predicate reads this file, not the standard library."""
    source = """
@app.route("/run")
def handler():
    subprocess.run("ping " + quote(request.args["host"]), shell=True)
"""
    assert _reaches(source) == [("handler", "run", 4)]


def test_a_concept_that_names_a_dotted_sink_ignores_another_calls_bare_name() -> None:
    concept = Concept(
        id="test.dotted-sink",
        weakness_id="WK-901",
        sink_calls=frozenset({"subprocess.run"}),
        source_properties=frozenset({"args"}),
    )
    other = """
@app.route("/run")
def handler():
    client.run(request.args["cmd"])
"""
    assert reach(other, concept) == []
    dotted = """
@app.route("/run")
def handler():
    subprocess.run(request.args["cmd"], shell=True)
"""
    assert [(r.sink, r.line) for r in reach(dotted, concept)] == [("subprocess.run", 4)]


def test_source_that_does_not_parse_raises_rather_than_guessing() -> None:
    with pytest.raises(SyntaxError):
        reach("def handler(:\n", CONCEPT)


SQL = Concept(
    id="test.sql-statement",
    weakness_id="WK-903",
    sink_calls=frozenset({"cursor.execute"}),
    source_properties=frozenset({"args"}),
    sink_argument=0,
)


def _sql(source: str) -> list[tuple[str, str, int]]:
    return [(r.function, r.sink, r.line) for r in reach(source, SQL)]


def test_a_statement_argument_carrying_request_data_is_one_flow() -> None:
    """The dangerous position is the statement text, and request data concatenated into it is the flow."""
    source = """
@app.route("/q")
def handler():
    cursor.execute("SELECT * FROM t WHERE name = '" + request.args["name"] + "'")
"""
    assert _sql(source) == [("handler", "cursor.execute", 4)]


def test_the_same_value_as_a_bound_positional_parameter_is_not_a_flow() -> None:
    """A value passed as a bound parameter is not the statement, and binding is the safe form."""
    source = """
@app.route("/q")
def handler():
    cursor.execute("SELECT * FROM t WHERE name = %s", (request.args["name"],))
"""
    assert _sql(source) == []


def test_the_same_value_as_a_bound_keyword_parameter_is_not_a_flow() -> None:
    source = """
@app.route("/q")
def handler():
    cursor.execute("SELECT * FROM t WHERE name = %s", params=(request.args["name"],))
"""
    assert _sql(source) == []


def test_a_constant_statement_is_not_a_flow() -> None:
    source = """
@app.route("/q")
def handler():
    cursor.execute("SELECT * FROM t WHERE name = 'fixed'")
"""
    assert _sql(source) == []


def test_a_concept_that_names_no_argument_still_checks_every_argument() -> None:
    """Naming an argument is opt-in: a concept without one behaves exactly as every concept did before it existed."""
    source = """
@app.route("/q")
def handler():
    cursor.execute("SELECT * FROM t WHERE name = %s", (request.args["name"],))
"""
    assert _reaches(source) == [("handler", "execute", 4)]


def test_a_parsed_tree_gives_the_same_flows_as_the_source_string() -> None:
    """The checker parses each file once and runs every concept over that tree, so both entry points must agree."""
    source = """
@app.route("/a")
def first(x):
    subprocess.run(x, shell=True)

@app.route("/b")
def second():
    command = "ls " + request.args["dir"]
    subprocess.run(command, shell=True)
"""
    assert reach_in_tree(ast.parse(source), CONCEPT) == reach(source, CONCEPT)
    assert [(r.function, r.line) for r in reach(source, CONCEPT)] == [("first", 4), ("second", 9)]
