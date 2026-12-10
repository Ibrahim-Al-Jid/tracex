"""The authorization-role predicate (1.6, WK-051): what it reports, and what it accepts as the server-side counterpart.

Each test is one case written as a source string, so the boundary is pinned without a fixture. Nothing here imports or
runs anything: the action and the request are names the predicate never resolves.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "authz_role.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_authz_role", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
AuthzConcept = _module.AuthzConcept
decisions = _module.decisions

CONCEPT = AuthzConcept(
    id="test.authz-from-client-role",
    weakness_id="WK-051",
    action_calls=frozenset({"delete", "execute", "commit", "publish", "grant", "revoke", "transfer", "update"}),
    role_hints=("role", "permission", "perm", "privilege", "admin", "authoriz", "scope", "is_staff", "is_superuser"),
)


def _findings(source: str) -> list[tuple[str, str, int]]:
    return [(r.function, r.sink, r.line) for r in decisions(ast.parse(source), CONCEPT)]


def test_a_request_role_compared_before_a_privileged_action_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.args["role"] == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == [("admin", "delete", 3)]


def test_a_request_role_held_in_a_name_and_compared_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    role = request.form["role"]
    if role in ADMIN_ROLES:
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == [("admin", "delete", 4)]


def test_a_request_flag_used_as_a_truthiness_test_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.json["is_admin"]:
        db.execute(statement)
    return "ok"
'''
    assert _findings(source) == [("admin", "execute", 3)]


def test_a_role_read_from_the_session_is_quiet() -> None:
    """The server-side counterpart: the decision does not depend on a value the caller supplied."""
    source = '''@route("/admin", methods=["POST"])
def admin():
    if session["role"] == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == []


def test_a_role_read_from_the_authenticated_user_is_quiet() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if current_user.role == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == []


def test_a_request_value_that_is_not_a_role_is_quiet() -> None:
    source = '''@route("/list", methods=["POST"])
def listing():
    if request.args["sort"] == "asc":
        db.execute(statement)
    return "ok"
'''
    assert _findings(source) == []


def test_a_role_comparison_whose_branch_renders_a_page_is_quiet() -> None:
    """The claim needs a privileged action behind the comparison, not a comparison on its own."""
    source = '''@route("/admin")
def admin():
    if request.args["role"] == "admin":
        return render("admin.html")
    return render("index.html")
'''
    assert _findings(source) == []


def test_a_role_from_a_request_header_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.headers.get("X-Role") == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == [("admin", "delete", 3)]


def test_an_authorization_call_on_a_request_value_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if user.has_permission(request.args["perm"]):
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == [("admin", "delete", 3)]


def test_a_denial_branch_is_not_the_privileged_action() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.args["role"] != "admin":
        abort(403)
    return "ok"
'''
    assert _findings(source) == []


def test_a_comparison_outside_a_handler_is_quiet() -> None:
    source = '''def check(role):
    if role == "admin":
        db.delete(record)
'''
    assert _findings(source) == []


def test_a_role_read_from_the_authenticated_request_user_is_quiet() -> None:
    """request.user is server-side state, not a value the caller sent."""
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.user.role == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == []


def test_a_user_object_passed_as_a_parameter_is_quiet() -> None:
    """Known gap, pinned: a handler parameter is not seeded as caller data, so this form is not reported."""
    source = '''@route("/admin", methods=["POST"])
def admin(user):
    if user.role == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == []


def test_a_request_query_flag_read_through_get_is_reported() -> None:
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.args.get("is_admin"):
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == [("admin", "delete", 3)]


def test_a_request_state_role_is_quiet() -> None:
    """request.state, like session, is the server's own state."""
    source = '''@route("/admin", methods=["POST"])
def admin():
    if request.state.role == "admin":
        db.delete(record)
    return "ok"
'''
    assert _findings(source) == []
