"""The CSRF policy predicate (1.6, WK-053): what it reports, and what it reads as not this shape.

Each test is one case of the boundary, written as a source string, so the boundary is pinned without a fixture: the
boundary decides whether the rule may claim a state-changing route is unprotected. Nothing here imports or runs anything.

The protection is appended to every source by default, because the concept's claim is a conjunction: a route exempted in a
file that never shows the protection switched on is not this shape. A case that wants the protection off, or absent, says
so.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "csrf_policy.py"

#: Appended after each source, so the handler's own line numbers stay what the case reads.
PROTECTED = 'app.config["WTF_CSRF_ENABLED"] = True\n'


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_csrf_policy", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
CsrfConcept = _module.CsrfConcept
exempted_routes = _module.exempted_routes

CONCEPT = CsrfConcept(
    id="test.csrf-exempt-route",
    weakness_id="WK-902",
    sink_calls=frozenset({"csrf.exempt", "csrf_exempt", "exempt"}),
    exempt_names=frozenset({"csrf_exempt"}),
    exempt_attributes=frozenset({"exempt"}),
    state_changing_methods=frozenset({"POST", "PUT", "PATCH", "DELETE"}),
    method_decorators=frozenset({"post", "put", "patch", "delete"}),
    protection_calls=frozenset({"CSRFProtect", "flask_wtf.csrf.CSRFProtect"}),
    protection_settings=frozenset({"WTF_CSRF_ENABLED", "CSRF_ENABLED"}),
    middleware_settings=frozenset({"MIDDLEWARE", "MIDDLEWARE_CLASSES"}),
    middleware_names=frozenset({"django.middleware.csrf.CsrfViewMiddleware", "CsrfViewMiddleware"}),
)


def _findings(source: str, protection: str = PROTECTED) -> list[tuple[str, int]]:
    return [(found.function, found.line) for found in exempted_routes(ast.parse(source + protection), CONCEPT)]


# Case 1: a POST route exempted by a decorator, in a file that shows the protection on, is reported on the exemption line.
def test_case_1_an_exempted_post_route_is_reported() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source) == [("transfer", 3)]


# Case 2: a POST route with no exemption is quiet, which is the protected form.
def test_case_2_a_protected_post_route_is_quiet() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
def transfer():
    return move_funds()
"""
    assert _findings(source) == []


# Case 3: an exempted route that accepts no state-changing method is quiet: a GET that changes nothing is not this shape.
def test_case_3_an_exempted_read_only_route_is_quiet() -> None:
    source = """
@app.route("/report")
@csrf.exempt
def report():
    return render()
"""
    assert _findings(source) == []


# Case 4: the exemption registered by the module-level call is read, and reported where the call is written.
def test_case_4_a_registered_exemption_is_reported() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
def transfer():
    return move_funds()


csrf.exempt(transfer)
"""
    assert _findings(source) == [("transfer", 7)]


# Case 5: explicit protection is not an exemption, whatever it is called.
def test_case_5_explicit_protection_is_quiet() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf_protect
def transfer():
    return move_funds()
"""
    assert _findings(source) == []


# Case 6: the method named in the decorator counts, which is the Flask 2 spelling.
def test_case_6_a_method_named_in_the_decorator_counts() -> None:
    source = """
@app.post("/transfer")
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source) == [("transfer", 3)]


# Case 7: a route that accepts a state-changing method among others is reported: the exemption covers all of them.
def test_case_7_a_mixed_method_list_is_reported() -> None:
    source = """
@app.route("/transfer", methods=["GET", "POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source) == [("transfer", 3)]


# Case 8: a PUT route is state-changing too.
def test_case_8_a_put_route_is_reported() -> None:
    source = """
@app.route("/profile", methods=["PUT"])
@csrf.exempt
def update_profile():
    return save()
"""
    assert _findings(source) == [("update_profile", 3)]


# Case 9: an exempted function that names no state-changing method anywhere is quiet, even with no route decorator.
def test_case_9_an_exempted_function_with_no_method_test_is_quiet() -> None:
    source = """
@csrf.exempt
def helper():
    return move_funds()
"""
    assert _findings(source) == []


# Case 10: a bare exempt decorator is not read as the framework's exemption, because any decorator could carry that name.
def test_case_10_a_bare_exempt_decorator_is_not_the_framework_exemption() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@exempt
def transfer():
    return move_funds()
"""
    assert _findings(source) == []


# Case 11: Django registers a view without listing its methods, so the method test in the body is what says it takes POST.
def test_case_11_a_method_test_in_the_body_counts() -> None:
    source = """
@csrf_exempt
def transfer(request):
    if request.method == "POST":
        return move_funds()
    return render()
"""
    assert _findings(source) == [("transfer", 2)]


# Case 12: an exempted view that names no state-changing method anywhere is quiet.
def test_case_12_an_exempted_view_with_no_method_test_is_quiet() -> None:
    source = """
@csrf_exempt
def report(request):
    return render()
"""
    assert _findings(source) == []


# Case 13: the protection switched off in this file is not the conjunction: there is nothing for the route to be exempt
# from, and the route is quiet.
def test_case_13_a_file_that_switches_the_protection_off_is_quiet() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source, protection="WTF_CSRF_ENABLED = False\n") == []


# Case 14: a file that never shows the protection is quiet. That is the false negative the record states: the exemption and
# the configuration are read from the same file, so a split configuration is not reported.
def test_case_14_a_file_that_shows_no_protection_is_quiet() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source, protection="") == []


# Case 15: Flask-WTF's CSRFProtect(app) call is the protection switched on.
def test_case_15_a_protection_call_counts() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source, protection="CSRFProtect(app)\n") == [("transfer", 3)]


# Case 16: a middleware list naming the CSRF middleware is the protection switched on.
def test_case_16_a_middleware_list_counts() -> None:
    source = """
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source, protection='MIDDLEWARE = ["django.middleware.csrf.CsrfViewMiddleware"]\n') == [
        ("transfer", 3)]


# Case 17: the protection switched on by assigning the extension to a name, and a state-changing route exempted through
# that name. This is the shape the review found missing: the assignment and the exemption are the defect.
def test_case_17_an_assigned_protection_with_an_exemption_is_reported() -> None:
    source = """
csrf = CSRFProtect(app)

@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
"""
    assert _findings(source, protection="") == [("transfer", 5)]


# Case 18: the same assignment with the exemption removed is quiet, which is the fixed form.
def test_case_18_an_assigned_protection_without_an_exemption_is_quiet() -> None:
    source = """
csrf = CSRFProtect(app)

@app.route("/transfer", methods=["POST"])
def transfer():
    return move_funds()
"""
    assert _findings(source, protection="") == []


def test_the_finding_says_what_it_found() -> None:
    found = exempted_routes(ast.parse("""
@app.route("/transfer", methods=["POST"])
@csrf.exempt
def transfer():
    return move_funds()
""" + PROTECTED), CONCEPT)
    assert [exemption.message for exemption in found] == [
        "this route is exempted from CSRF protection while the application protects its other routes"]
