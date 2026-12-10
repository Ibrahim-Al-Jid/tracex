"""The route-guard predicates (5.2, WK-085 and WK-086): what each one reports, and what it reads as not this shape.

Each test is one case of the boundary, written as a source string, so the boundary is pinned without a fixture: the pair
decides whether the engine may claim a state-changing route is reachable by anyone, or by any signed-in account. Nothing
here imports or runs anything.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

CHECKS = Path(__file__).resolve().parents[1] / "checks"


def _load(name: str):
    sys.path.insert(0, str(CHECKS))
    spec = importlib.util.spec_from_file_location(name, CHECKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_module = _load("route_guard")
RouteGuardConcept = _module.RouteGuardConcept
unguarded_routes = _module.unguarded_routes

PUBLIC = frozenset({"login", "signin", "signup", "register", "reset", "verify", "webhook", "health", "public"})
METHODS = frozenset({"post", "put", "patch", "delete"})
STATE = frozenset({"POST", "PUT", "PATCH", "DELETE"})

AUTHENTICATION = RouteGuardConcept(
    id="test.route-without-auth-guard", weakness_id="WK-903", guard="authentication",
    auth_decorators=frozenset({"login_required", "jwt_required", "require_login"}),
    auth_calls=frozenset({"require_login", "verify_token"}),
    auth_attributes=frozenset({"is_authenticated"}),
    authorization_decorators=frozenset({"permission_required"}),
    authorization_calls=frozenset({"check_permission"}),
    authorization_attributes=frozenset({"is_admin"}),
    method_decorators=METHODS, state_changing_methods=STATE, public_names=PUBLIC,
)
AUTHORIZATION = RouteGuardConcept(
    id="test.route-without-authz-check", weakness_id="WK-904", guard="authorization",
    auth_decorators=frozenset({"login_required", "jwt_required", "require_login"}),
    auth_calls=frozenset({"require_login", "verify_token"}),
    auth_attributes=frozenset({"is_authenticated"}),
    authorization_decorators=frozenset({"permission_required"}),
    authorization_calls=frozenset({"check_permission"}),
    authorization_attributes=frozenset({"is_admin", "is_owner"}),
    method_decorators=METHODS, state_changing_methods=STATE, public_names=PUBLIC,
)

ROUTE = ('class _App:\n'
         '    def route(self, path, methods=None):\n'
         '        def register(function):\n'
         '            return function\n'
         '        return register\n\n'
         '    post = put = patch = delete = route\n\n\n'
         'app = _App()\n\n\n')


def found(source: str, concept: RouteGuardConcept = AUTHENTICATION) -> list[str]:
    return [hit.function for hit in unguarded_routes(ast.parse(ROUTE + source), concept)]


def test_a_state_changing_route_with_no_guard_is_reported():
    assert found('@app.route("/transfer", methods=["POST"])\ndef transfer():\n    return move()\n') == ["transfer"]


def test_a_read_only_route_is_not_this_shape():
    assert found('@app.route("/orders", methods=["GET"])\ndef orders():\n    return list_all()\n') == []


def test_a_method_named_by_the_decorator_makes_the_route_state_changing():
    # Flask 2's ``@app.post`` names the method in the decorator itself, so the handler needs no methods list and no test of
    # the request's method to be read as a write.
    assert found('@app.post("/orders")\ndef orders():\n    return save()\n') == ["orders"]


def test_a_method_tested_in_the_body_makes_the_route_state_changing():
    source = ('@app.route("/orders")\n@login_required\ndef orders():\n    if request.method == "POST":\n'
              '        save()\n    return 1\n')
    assert found(source, AUTHORIZATION) == ["orders"]


def test_a_decorator_guard_is_read():
    source = '@app.route("/transfer", methods=["POST"])\n@login_required\ndef transfer():\n    return move()\n'
    assert found(source) == []


def test_a_guard_called_in_the_body_is_read():
    source = '@app.route("/transfer", methods=["POST"])\ndef transfer():\n    require_login()\n    return move()\n'
    assert found(source) == []


def test_a_read_of_is_authenticated_is_read():
    source = ('@app.route("/transfer", methods=["POST"])\ndef transfer():\n    if not current_user.is_authenticated:\n'
              '        abort(401)\n    return move()\n')
    assert found(source) == []


def test_a_public_handler_name_is_not_reported():
    assert found('@app.route("/login", methods=["POST"])\ndef login():\n    return start_session()\n') == []


def test_the_authorization_concept_reports_an_authenticated_route_with_no_check():
    source = ('@app.route("/orders", methods=["POST"])\n@login_required\ndef update_order():\n'
              '    return save_order()\n')
    assert found(source, AUTHORIZATION) == ["update_order"]


def test_the_authorization_concept_is_silent_on_a_route_that_never_authenticates():
    source = '@app.route("/orders", methods=["POST"])\ndef update_order():\n    return save_order()\n'
    assert found(source, AUTHORIZATION) == []
    assert found(source, AUTHENTICATION) == ["update_order"]


def test_an_ownership_test_or_a_permission_is_read_as_authorization():
    permitted = ('@app.route("/orders", methods=["POST"])\n@login_required\n@permission_required("orders:write")\n'
                 'def update_order():\n    return save_order()\n')
    owned = ('@app.route("/orders", methods=["POST"])\n@login_required\ndef update_order():\n'
             '    if not current_user.is_owner(order):\n        abort(403)\n    return save_order()\n')
    assert found(permitted, AUTHORIZATION) == []
    assert found(owned, AUTHORIZATION) == []
