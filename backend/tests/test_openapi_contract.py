"""What the committed contract says about the API's behaviour, held to the application that answers it.

``test_contract_responses.py`` calls the routes and holds the live answers against this document. This file is the other
half: the declarations a route signature cannot express, read from the committed file and checked against the modules
that decide them (``session_policy.py``, ``authz_matrix.py``, ``idempotency.py``, ``middleware.py``), so a rename in one
of those cannot leave the document describing a policy the server does not enforce.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from tracex.api.idempotency import KEY_HEADER, REPLAYED_HEADER
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER

SPEC = importlib.util.spec_from_file_location("export_openapi", Path(__file__).parents[1] / "scripts" / "export_openapi.py")
mod = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(mod)  # type: ignore[union-attr]

DOCUMENT = json.loads(mod.TARGET.read_text())
METHODS = ("get", "post", "put", "patch", "delete")
UNSAFE = ("post", "put", "patch", "delete")

#: The three probes answer from the process, before a session exists, and say so in their own bodies (TX-026, TX-028).
PROBES = frozenset({"/v1/health", "/v1/health/live", "/v1/health/ready"})

#: The mutations that carry no Idempotency-Key, and why each needs none (ADR-026, TX-079). A mutation that writes twice
#: on a retry is not in here: it carries the header instead.
UNKEYED = {
    ("patch", "/v1/account"):
        "a set: writing the same value twice leaves the account as it was",
    ("put", "/v1/account/code-sharing"):
        "a set: the same choice twice changes nothing, and the route says so",
    ("put", "/v1/account/default-model"):
        "a set: the same model twice changes nothing",
    ("post", "/v1/logout"):
        "a revoke: a session already revoked answers 204 again",
    ("post", "/v1/projects/{project_id}/assets"):
        "the identifier is the natural key: a second create is a 409, never a second row",
    ("post", "/v1/model-connections/{connection_id}/verify"):
        "an attempt, appended to the verification history rather than a state a retry would duplicate",
    ("post", "/v1/projects/{project_id}/artifact-links"):
        "the pair is the natural key, in order: a retry lands on the same row and re-verifies it, so a replay "
        "replaces a verdict instead of writing a second link",
}

#: The lists that carry no cursor, and why (ADR-022's later decision, TX-078). `VerificationHistoryOut` grows with the
#: attempts made, so it is named an exception with no claimed bound rather than described as bounded.
UNPAGED = {
    "ToolRunListOut": "bounded by the checks a scan runs, which is the configured tool catalogue",
    "ProviderListOut": "the configured provider catalogue",
    "ModelListOut": "one provider's catalogue, one page of the provider's answer",
    "AvailableInstallationListOut": "one page of GitHub's answer, whose own paging is not exposed yet",
    "RepositoryListOut": "one page of GitHub's answer, whose own paging is not exposed yet",
    "VerificationHistoryOut": "grows with every verification attempt; an exception, not a bounded list",
}


def _operations() -> list[tuple[str, str, dict]]:
    return [(method.upper(), path, operation)
            for path, item in DOCUMENT["paths"].items()
            for method, operation in item.items() if method in METHODS]


def _guarded(path: str) -> bool:
    """Whether the document claims a session for this path: the probes and the sign-in routes do not have one."""
    return path.startswith("/v1") and path not in PROBES


def test_contract_is_current():
    assert mod.TARGET.read_text() == mod.render()


def test_contract_documents_the_security_relevant_routes():
    spec = json.loads(mod.TARGET.read_text())
    for path in ("/auth/login", "/auth/register", "/auth/password-reset/request", "/auth/password-reset/confirm",
                 "/v1/model-connections", "/v1/projects/{project_id}/scans/{scan_id}/export"):
        assert path in spec["paths"]
    assert "secret_ref" not in json.dumps(spec)


def test_the_session_cookie_and_the_csrf_header_are_named_as_the_server_reads_them():
    schemes = DOCUMENT["components"]["securitySchemes"]
    assert schemes["sessionCookie"] == {**schemes["sessionCookie"], "type": "apiKey", "in": "cookie",
                                        "name": COOKIE_NAME}
    assert schemes["csrfToken"] == {**schemes["csrfToken"], "type": "apiKey", "in": "header",
                                    "name": "X-CSRF-Token"}
    # Header names are case-insensitive; this is the one the server reads.
    assert schemes["csrfToken"]["name"].lower() == CSRF_HEADER.lower()


def test_every_guarded_operation_requires_the_session_and_every_unsafe_one_the_csrf_header():
    wrong: list[str] = []
    for method, path, operation in _operations():
        security = operation.get("security")
        if not _guarded(path):
            # Said explicitly rather than left out: a probe or a sign-in route takes no cookie, and a client reading the
            # document should see that decision instead of guessing at an empty field.
            if security != []:
                wrong.append(f"{method} {path}: expected no session, declared {security}")
            continue
        if not security:
            wrong.append(f"{method} {path}: no session declared")
            continue
        requirements = security[0]
        if "sessionCookie" not in requirements:
            wrong.append(f"{method} {path}: no session cookie in {requirements}")
        if method.lower() in UNSAFE and "csrfToken" not in requirements:
            wrong.append(f"{method} {path}: unsafe without the CSRF header")
        if method.lower() not in UNSAFE and "csrfToken" in requirements:
            wrong.append(f"{method} {path}: a safe method does not need the CSRF header")
    assert wrong == [], wrong


def test_every_operation_declares_the_one_error_body():
    assert "Error" in DOCUMENT["components"]["schemas"]
    wrong: list[str] = []
    for method, path, operation in _operations():
        errors = {status: response for status, response in operation["responses"].items()
                  if status.startswith(("4", "5"))}
        if not errors:
            wrong.append(f"{method} {path}: declares no failure at all")
        for status, response in errors.items():
            schema = response.get("content", {}).get("application/json", {}).get("schema", {})
            if (method, path, status) == ("GET", "/v1/health/ready", "503"):
                # The probe's own body, by design: a probe reads `status`, not the API's error shape.
                assert schema.get("$ref", "").endswith("ProbeOut"), schema
                continue
            if schema.get("$ref", "") != "#/components/schemas/Error":
                wrong.append(f"{method} {path} {status}: {schema}")
    assert wrong == [], wrong


def test_every_unsafe_mutation_either_carries_a_key_or_is_named_as_needing_none():
    unkeyed = {(method.lower(), path) for method, path, operation in _operations()
               if method.lower() in UNSAFE and path.startswith("/v1")
               and not any(parameter.get("in") == "header" and parameter.get("name") == KEY_HEADER
                           for parameter in operation.get("parameters", []))}
    assert unkeyed == set(UNKEYED), sorted(unkeyed ^ set(UNKEYED))


def test_a_keyed_mutation_declares_the_replay_header_and_every_answer_the_request_id():
    for method, path, operation in _operations():
        keyed = any(parameter.get("in") == "header" and parameter.get("name") == KEY_HEADER
                    for parameter in operation.get("parameters", []))
        for status, response in operation["responses"].items():
            headers = response.get("headers", {})
            assert "X-Request-Id" in headers, f"{method} {path} {status} does not declare X-Request-Id"
            assert (REPLAYED_HEADER in headers) == keyed, f"{method} {path} {status}: replay header on a " \
                                                                f"{'keyed' if keyed else 'unkeyed'} operation"


def test_the_cookie_writing_and_download_routes_declare_the_headers_they_send():
    assert "Set-Cookie" in DOCUMENT["paths"]["/auth/login"]["post"]["responses"]["204"]["headers"]
    assert "Set-Cookie" in DOCUMENT["paths"]["/v1/logout"]["post"]["responses"]["204"]["headers"]
    for path in ("/v1/projects/{project_id}/scans/{scan_id}/export",
                 "/v1/projects/{project_id}/scans/{scan_id}/report.pdf"):
        assert "Content-Disposition" in DOCUMENT["paths"][path]["get"]["responses"]["200"]["headers"], path


def test_every_list_either_carries_a_cursor_or_is_named_as_unpaged():
    schemas = DOCUMENT["components"]["schemas"]
    unpaged = set()
    for name, schema in schemas.items():
        if not name.endswith("ListOut") and name != "VerificationHistoryOut":
            continue
        if "next_cursor" not in schema.get("properties", {}):
            unpaged.add(name)
    assert unpaged == set(UNPAGED), sorted(unpaged ^ set(UNPAGED))


def test_the_report_body_is_declared_as_the_component_the_route_serves():
    schema = DOCUMENT["components"]["schemas"]["TracexReport"]
    assert schema["type"] == "object"
    served = DOCUMENT["paths"]["/v1/projects/{project_id}/scans/{scan_id}/report"]["get"]["responses"]["200"]
    assert served["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/TracexReport"
    for key in ("project", "asset", "manifest", "fallbacks", "comparison", "findings", "coverage"):
        assert key in schema["properties"], key


#: The answers a route gives that its signature cannot express, each with the module that decides it. A route that
#: declares 201 as its own status and answers 200 on a repeat, or refuses with a 409 before producing bytes, leaves the
#: document promising an answer the caller does not get. These are the ones the audit found (1-F02), named here so the
#: document cannot lose them again without this failing.
DECLARED_ANSWERS = {
    ("get", "/v1/projects/{project_id}/scans/{scan_id}/export"): ("409",),
    ("get", "/v1/projects/{project_id}/scans/{scan_id}/report.pdf"): ("409",),
    ("get", "/v1/projects/{project_id}/scans/{scan_id}/report.sarif"): ("409",),
    ("post", "/v1/projects/{project_id}/artifact-links"): ("200",),
}


def test_the_answers_a_signature_cannot_express_are_declared() -> None:
    """Each export names the 409 it refuses with, and the link route names the 200 a revalidation answers.

    Read from the committed document, which `test_contract_is_current` holds to the application, so this asserts the
    served document and not a copy of it. The refusals are `report_not_ready`, `no_report` and
    `report_storage_unsupported`; the 200 is the second verdict on an existing pair.
    """
    for (method, path), statuses in DECLARED_ANSWERS.items():
        responses = DOCUMENT["paths"][path][method]["responses"]
        for status in statuses:
            assert status in responses, f"{method.upper()} {path} does not declare {status}"
            body = responses[status].get("content", {}).get("application/json", {}).get("schema")
            assert body is not None, f"{status} on {method.upper()} {path} declares no body"
