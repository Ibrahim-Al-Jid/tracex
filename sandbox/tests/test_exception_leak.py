"""The exception-detail predicate (1.6, WK-047): what it reports, and what it reads as not a leak.

Each test is one case of the boundary, written as a source string, so the boundary is pinned without a fixture: the
boundary decides whether the rule may claim an error detail reaches the client. Nothing here imports or runs anything.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "exception_leak.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_exception_leak", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
ExceptionConcept = _module.ExceptionConcept
leaked_details = _module.leaked_details

CONCEPT = ExceptionConcept(
    id="test.exception-detail-to-client",
    weakness_id="WK-903",
    formatter_calls=frozenset({"traceback.format_exc", "traceback.format_exception", "traceback.format_exception_only",
                               "traceback.format_tb", "traceback.format_stack", "sys.exc_info", "exc_info",
                               "format_exc"}),
    response_calls=frozenset({"jsonify", "Response", "make_response", "HttpResponse", "JsonResponse"}),
    sink_calls=frozenset({"traceback", "jsonify", "Response", "make_response", "HttpResponse", "JsonResponse",
                          "exc_info"}),
)


def _findings(source: str) -> list[tuple[str, int]]:
    return [(found.function, found.line) for found in leaked_details(ast.parse(source), CONCEPT)]


# Case 1: the caught exception's message goes straight into the response body.
def test_case_1_the_exception_message_in_the_body_is_reported() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
"""
    assert _findings(source) == [("report", 7)]


# Case 2: the exception object itself is the body.
def test_case_2_the_exception_object_as_the_body_is_reported() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except ValueError as exc:
        return str(exc)
"""
    assert _findings(source) == [("report", 7)]


# Case 3: a formatted traceback is the detail itself, with nothing caught in the handler.
def test_case_3_a_formatted_traceback_is_reported() -> None:
    source = """
@app.route("/report")
def report():
    return jsonify({"error": traceback.format_exc()}), 500
"""
    assert _findings(source) == [("report", 4)]


# Case 4: the detail is bound to a name first, then returned.
def test_case_4_a_detail_bound_to_a_name_is_reported() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except Exception as exc:
        detail = exc.args[0]
        return Response(detail)
"""
    assert _findings(source) == [("report", 8)]


# Case 5: logging the detail and returning the handler's own message is the safe form.
def test_case_5_logging_the_detail_is_quiet() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except Exception as exc:
        logger.exception("report failed: %s", exc)
        return jsonify({"error": "internal error"}), 500
"""
    assert _findings(source) == []


# Case 6: re-raising leaves the response to the framework, which is not this handler returning the detail.
def test_case_6_a_re_raise_is_quiet() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except ValueError:
        raise
"""
    assert _findings(source) == []


# Case 7: a handler with no exception handling and no formatted traceback has no detail to leak.
def test_case_7_a_handler_with_no_error_path_is_quiet() -> None:
    source = """
@app.route("/report")
def report():
    return jsonify({"ok": True})
"""
    assert _findings(source) == []


# Case 8: the detail passed through a call the concept does not name ends the flow there.
def test_case_8_a_detail_through_an_unlisted_call_is_not_followed() -> None:
    source = """
@app.route("/report")
def report():
    try:
        build()
    except Exception as exc:
        return render_template("error.html", message=describe(exc))
"""
    assert _findings(source) == []


# Case 9: an exception the handler raises itself is not a caught detail.
def test_case_9_an_exception_the_handler_raises_is_quiet() -> None:
    source = """
@app.route("/report")
def report():
    return jsonify({"error": str(ValueError("bad"))})
"""
    assert _findings(source) == []


def test_the_finding_says_what_it_found() -> None:
    found = leaked_details(ast.parse("""
@app.route("/report")
def report():
    try:
        build()
    except Exception as exc:
        return str(exc)
"""), CONCEPT)
    assert [leak.message for leak in found] == ["an exception detail reaches the response the handler returns"]
