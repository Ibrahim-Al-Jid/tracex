"""The file-read predicate (1.6, WK-049): what it reports, and what it accepts as the containment check.

Each test is one case written as a source string, so the boundary is pinned without a fixture. Nothing here imports or
runs anything: the read call and the directory it reads from are names the predicate never resolves.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "file_read.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_file_read", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
FileReadConcept = _module.FileReadConcept
unguarded_reads = _module.unguarded_reads

CONCEPT = FileReadConcept(
    id="test.request-path-built-filename",
    weakness_id="WK-049",
    read_calls=frozenset({"open", "send_file", "send_from_directory", "FileResponse", "read_text", "read_bytes"}),
    path_argument_name="path",
    path_arguments=(("send_from_directory", 1),),
    path_builders=_module.PATH_BUILDERS,
    sanitisers=_module.SANITISERS,
    containment_calls=_module.CONTAINMENT_CALLS,
    allow_list_hints=_module.ALLOW_LIST_HINTS,
)


def _findings(source: str) -> list[tuple[str, str, int]]:
    return [(r.function, r.sink, r.line) for r in unguarded_reads(__import__("ast").parse(source), CONCEPT)]


def test_a_path_joined_from_request_data_and_read_is_reported() -> None:
    source = '''@route("/download")
def download():
    name = request.args["f"]
    return open(os.path.join(BASE, name)).read()
'''
    assert _findings(source) == [("download", "open", 4)]


def test_a_path_taken_through_realpath_before_the_read_is_still_reported() -> None:
    """The shape the flow predicate loses: the read is one call further along, and nothing constrains the value."""
    source = '''@route("/download")
def download():
    name = request.args["f"]
    path = os.path.realpath(os.path.join(BASE, name))
    return open(path).read()
'''
    assert _findings(source) == [("download", "open", 5)]


def test_a_path_taken_through_abspath_before_the_read_is_still_reported() -> None:
    source = '''@route("/download")
def download():
    name = request.args["f"]
    path = os.path.abspath(os.path.join(BASE, name))
    return send_file(path)
'''
    assert _findings(source) == [("download", "send_file", 5)]


def test_a_prefix_test_that_leaves_the_handler_gates_the_read() -> None:
    source = '''@route("/download")
def download():
    name = request.args["f"]
    path = os.path.realpath(os.path.join(BASE, name))
    if not path.startswith(BASE + os.sep):
        abort(404)
    return open(path).read()
'''
    assert _findings(source) == []


def test_a_prefix_test_on_the_unnormalised_join_does_not_gate_the_read() -> None:
    """A parent-directory segment passes a prefix test on the joined path, so the same test proves nothing there."""
    source = '''@route("/download")
def download():
    path = os.path.join(BASE, request.args["f"])
    if not path.startswith(BASE):
        abort(404)
    return open(path).read()
'''
    assert _findings(source) == [("download", "open", 6)]


def test_a_relative_to_test_that_raises_gates_the_read() -> None:
    source = '''@route("/download")
def download():
    path = Path(BASE) / request.args["f"]
    if not path.resolve().is_relative_to(BASE):
        raise ValueError("outside the directory")
    return path.read_text()
'''
    assert _findings(source) == []


def test_a_common_path_test_gates_the_read() -> None:
    source = '''@route("/download")
def download():
    path = os.path.join(BASE, request.args["f"])
    if os.path.commonpath([BASE, path]) != BASE:
        return "not found"
    return open(path).read()
'''
    assert _findings(source) == []


def test_a_check_that_only_logs_does_not_gate_the_read() -> None:
    source = '''@route("/download")
def download():
    path = os.path.join(BASE, request.args["f"])
    if not path.startswith(BASE):
        log.warning("outside the directory: %s", path)
    return open(path).read()
'''
    assert _findings(source) == [("download", "open", 6)]


def test_a_check_that_runs_after_the_read_does_not_gate_it() -> None:
    source = '''@route("/download")
def download():
    path = os.path.join(BASE, request.args["f"])
    data = open(path).read()
    if not path.startswith(BASE):
        abort(404)
    return data
'''
    assert _findings(source) == [("download", "open", 4)]


def test_a_basename_on_the_name_makes_the_read_quiet() -> None:
    source = '''@route("/download")
def download():
    name = os.path.basename(request.args["f"])
    return open(os.path.join(BASE, name)).read()
'''
    assert _findings(source) == []


def test_a_membership_test_against_an_allow_list_gates_the_read() -> None:
    source = '''@route("/download")
def download():
    name = request.args["f"]
    if name not in ALLOWED_FILES:
        abort(404)
    return open(os.path.join(BASE, name)).read()
'''
    assert _findings(source) == []


def test_a_handler_parameter_is_request_data() -> None:
    source = '''@route("/download/<name>")
def download(name):
    return send_from_directory(BASE, name)
'''
    assert _findings(source) == [("download", "send_from_directory", 3)]


def test_a_constant_path_is_quiet() -> None:
    source = '''@route("/readme")
def readme():
    return open(os.path.join(BASE, "README.md")).read()
'''
    assert _findings(source) == []


def test_a_path_read_outside_a_handler_is_quiet() -> None:
    source = '''def load(name):
    return open(os.path.join(BASE, name)).read()
'''
    assert _findings(source) == []


def test_the_path_passed_by_keyword_is_reported() -> None:
    source = '''@route("/download")
def download():
    return send_file(path=os.path.join(BASE, request.form["f"]))
'''
    assert _findings(source) == [("download", "send_file", 3)]


def test_a_path_taken_through_a_no_argument_resolve_is_reported() -> None:
    """A zero-argument call on a path is that path: resolve() must not end the flow."""
    source = '''@route("/download")
def download():
    path = Path(BASE, request.args["f"]).resolve()
    return open(path)
'''
    assert _findings(source) == [("download", "open", 4)]
