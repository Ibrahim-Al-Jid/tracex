"""The outbound-URL predicate (1.6, WK-052): what it reports, and what it reads as a gate.

Each test is one case of the boundary, written as a source string, so the boundary is pinned without a fixture: the boundary
decides whether the rule may claim the caller chooses where the server connects. Nothing here imports or runs anything.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "outbound_url.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_outbound_url", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
UrlConcept = _module.UrlConcept
unguarded_calls = _module.unguarded_calls

CONCEPT = UrlConcept(
    id="test.request-url-outbound",
    weakness_id="WK-905",
    sink_calls=frozenset({"requests.get", "requests.post", "urllib.request.urlopen", "urlopen"}),
    source_properties=frozenset({"args", "form", "json", "headers", "params"}),
    allow_list_hints=("allowed", "allow_list", "allowlist", "whitelist", "hosts", "permitted", "domains"),
)


def _findings(source: str) -> list[tuple[str, int]]:
    return [(found.function, found.line) for found in unguarded_calls(ast.parse(source), CONCEPT)]


# Case 1: the URL is the request's value, and nothing checks it.
def test_case_1_an_unchecked_request_url_is_reported() -> None:
    source = """
@app.route("/fetch", methods=["POST"])
def fetch():
    return requests.get(request.args["next"])
"""
    assert _findings(source) == [("fetch", 4)]


# Case 2: the host is checked against an allow-list before the call, which is the safe form.
def test_case_2_a_host_allow_listed_url_is_quiet() -> None:
    source = """
ALLOWED_HOSTS = {"api.example.com"}

@app.route("/fetch", methods=["POST"])
def fetch():
    url = request.args["next"]
    host = urlsplit(url).hostname
    if host not in ALLOWED_HOSTS:
        return abort(400)
    return requests.get(url)
"""
    assert _findings(source) == []


# Case 3: the URL is a constant, so the request chooses nothing about where the call goes.
def test_case_3_a_constant_url_is_quiet() -> None:
    source = """
@app.route("/fetch", methods=["POST"])
def fetch():
    return requests.get("https://api.example.com/status")
"""
    assert _findings(source) == []


# Case 4: the host is constant and the request supplies the path, so the caller does not choose where the call goes.
def test_case_4_a_constant_base_with_a_request_path_is_reported() -> None:
    source = """
@app.route("/fetch", methods=["POST"])
def fetch():
    return requests.get("https://api.example.com/" + request.args["path"])
"""
    assert _findings(source) == [("fetch", 4)]


# Case 5: a scheme check says nothing about the host, so the call is still the caller's to choose.
def test_case_5_a_scheme_only_check_is_reported() -> None:
    source = """
@app.route("/fetch", methods=["POST"])
def fetch():
    url = request.args["next"]
    if urlsplit(url).scheme not in ("http", "https"):
        abort(400)
    return requests.get(url)
"""
    assert _findings(source) == [("fetch", 7)]


# Case 6: the handler checks one request value's host and calls out with a different one. The check is on a value the call
# never uses, so it gates nothing, and the call is reported. This is the case that shows the gate is tied to the
# destination rather than to the handler.
def test_case_6_a_check_on_another_value_does_not_gate_the_call() -> None:
    source = """
ALLOWED_HOSTS = {"api.example.com"}

@app.route("/proxy", methods=["POST"])
def proxy():
    checked = request.args["next"]
    host = urlsplit(checked).hostname
    if host not in ALLOWED_HOSTS:
        return abort(400)
    return requests.get(request.args["target"])
"""
    assert _findings(source) == [("proxy", 10)]


# Case 7: the same handler with the call using the value that was checked, which is the safe form and the control for
# case 6: the tie does not simply report every allow-listed handler.
def test_case_7_a_check_on_the_value_the_call_uses_is_quiet() -> None:
    source = """
ALLOWED_HOSTS = {"api.example.com"}

@app.route("/proxy", methods=["POST"])
def proxy():
    checked = request.args["next"]
    host = urlsplit(checked).hostname
    if host not in ALLOWED_HOSTS:
        return abort(400)
    return requests.get(checked)
"""
    assert _findings(source) == []


def test_the_finding_says_what_it_found() -> None:
    found = unguarded_calls(ast.parse("""
@app.route("/fetch", methods=["POST"])
def fetch():
    return requests.get(request.args["next"])
"""), CONCEPT)
    assert [call.message for call in found] == [
        "the URL of this outbound request comes from the request, with no host check gating the call"]
