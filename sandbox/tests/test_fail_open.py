"""The fail-open predicate (1.6, WK-048): what it reports, and what it reads as a branch that denies.

Each test is one case of the boundary, written as a source string, so the boundary is pinned without a fixture: the
boundary decides whether the rule may claim an authorisation failure permits the work. Nothing here imports or runs
anything.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "fail_open.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_fail_open", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
FailOpenConcept = _module.FailOpenConcept
open_failures = _module.open_failures

CONCEPT = FailOpenConcept(
    id="test.failure-path-fails-open",
    weakness_id="WK-904",
    authz_calls=frozenset({"authorize", "check_permission", "require_role", "permission_required"}),
    deny_calls=frozenset({"abort", "redirect", "forbid", "send_error"}),
    action_calls=frozenset({"create", "delete", "update", "save", "transfer", "grant"}),
    sink_calls=frozenset({"authorize", "check_permission", "require_role", "permission_required", "abort", "redirect",
                          "forbid", "send_error", "create", "delete", "update", "save", "transfer", "grant"}),
)


def _findings(source: str) -> list[tuple[str, int]]:
    return [(found.function, found.line) for found in open_failures(ast.parse(source), CONCEPT)]


# Case 1: the failure branch passes, and the handler answers the request as if the check had succeeded.
def test_case_1_a_passing_failure_branch_is_reported() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        pass
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == [("create_user", 5)]


# Case 2: the failure branch aborts, which closes the path.
def test_case_2_a_failure_branch_that_aborts_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        abort(403)
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == []


# Case 3: the failure branch returns a refusal, which closes the path just as plainly.
def test_case_3_a_failure_branch_that_returns_a_refusal_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        return jsonify({"error": "forbidden"}), 403
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == []


# Case 4: the failure branch sets a flag, and the next statement refuses on it. That denies through a flag.
def test_case_4_a_flag_the_next_statement_gates_on_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    allowed = True
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        allowed = False
    if not allowed:
        return jsonify({"error": "forbidden"}), 403
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == []


# Case 5: logging the failure and carrying on is still failing open: nothing about the path changed.
def test_case_5_a_failure_branch_that_only_logs_is_reported() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        logger.warning("authorisation failed")
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == [("create_user", 5)]


# Case 6: a try that protects something other than an authorisation check is not this shape.
def test_case_6_a_try_around_an_unrelated_call_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        limit = int(request.form["limit"])
    except ValueError:
        pass
    return jsonify(users.list(limit))
"""
    assert _findings(source) == []


# Case 7: nothing follows the try, so the failure branch does not let anything through.
def test_case_7_nothing_after_the_try_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        pass
"""
    assert _findings(source) == []


# Case 8: the statement after the try is a refusal, so the failure branch leads to a refusal rather than the work.
def test_case_8_a_refusal_after_the_try_is_quiet() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except PermissionError:
        pass
    return jsonify({"error": "forbidden"}), 403
"""
    assert _findings(source) == []


# Case 9: the statement after the try changes state, which is the work the check was protecting.
def test_case_9_a_state_change_after_the_try_is_reported() -> None:
    source = """
@app.route("/admin/transfer", methods=["POST"])
def transfer():
    try:
        check_permission(request.headers["X-Token"], "transfer")
    except PermissionError:
        pass
    users.transfer(request.form["amount"])
"""
    assert _findings(source) == [("transfer", 5)]


# Case 10: one denying handler is not enough when another passes: the passing one still permits the path.
def test_case_10_a_passing_handler_beside_a_denying_one_is_reported() -> None:
    source = """
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(request.headers["X-Token"], "admin")
    except TimeoutError:
        abort(503)
    except PermissionError:
        pass
    return jsonify(users.create(request.form["name"]))
"""
    assert _findings(source) == [("create_user", 5)]


def test_the_finding_says_what_it_found() -> None:
    found = open_failures(ast.parse("""
@app.route("/admin/users", methods=["POST"])
def create_user():
    try:
        authorize(token, "admin")
    except PermissionError:
        pass
    return jsonify(users.create(name))
"""), CONCEPT)
    assert [failure.message for failure in found] == [
        "the failure branch of this authorisation check does not deny, and the path continues past it"]
