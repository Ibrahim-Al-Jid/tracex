"""What the contract declares beyond the route signatures: the session, the CSRF header, the error body and the headers.

FastAPI derives the document from the signatures, and a signature cannot say three things this API does. The session is
a cookie every guarded operation needs and ``Depends(principal_dep)`` does not name. The CSRF header is refused on every
unsafe method, which is one dependency's job rather than a parameter. And every 4xx/5xx answer leaves through one
envelope with one body, while the generator documents the shape of whichever model a route happens to annotate.

So the extra declarations are added here, once, from the application's own routes: an operation is declared guarded
because the route depends on the principal, not because its path looks private. The committed file is therefore the
document the app serves, and neither can drift from the other.

The two probe answers are the exception the contract names rather than hides: ``/v1/health`` and ``/v1/health/live``
answer from the process, ``/v1/health/ready`` answers 503 with its own ``status`` body, and none of the three asks for a
session (TX-026, TX-028). ``/auth/*`` is pre-session by design: it is how a session is obtained.
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import FastAPI
from fastapi.routing import APIRoute

from tracex.api.deps import Deps
from tracex.api.idempotency import KEY_HEADER, REPLAYED_HEADER
from tracex.api.schemas.report import TracexReport
from tracex.security.authz_matrix import SAFE_METHODS
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER

SESSION_SCHEME: Final = "sessionCookie"
CSRF_SCHEME: Final = "csrfToken"
#: The header the server reads is `CSRF_HEADER`, in lower case; HTTP header names are case-insensitive and the canonical
#: spelling is what a reader of the document expects. A test holds the two together.
CSRF_HEADER_DECLARED: Final = "X-CSRF-Token"
REQUEST_ID_HEADER: Final = "X-Request-Id"
OPERATIONS: Final = ("get", "post", "put", "patch", "delete")
ERROR_SCHEMA: Final = "Error"
REPORT_SCHEMA: Final = "TracexReport"

ERROR_REF: Final[dict[str, str]] = {"$ref": f"#/components/schemas/{ERROR_SCHEMA}"}

ERROR_BODY: Final[dict[str, Any]] = {
    "type": "object",
    "description": "Every 4xx and 5xx answer the API gives is this body, from any route and from the edge of it: a path "
                   "that does not exist and a method a route does not serve answer it too, so a client branches on one "
                   "shape instead of one per failure.",
    "required": ["code", "message", "request_id", "retryable"],
    "properties": {
        "code": {"type": "string", "description": "Stable code the client branches on, e.g. `not_found` or `conflict`."},
        "message": {"type": "string", "description": "One sentence a person can read. Never a stack trace or a "
                                                     "provider's own words."},
        "request_id": {"type": "string", "description": "The `X-Request-Id` of the request that failed, so a report "
                                                        "can be matched to a log line."},
        "retryable": {"type": "boolean", "description": "True when the same request may succeed later unchanged."},
    },
}

#: The answers the envelope gives whatever the route is: an unmapped failure, and the two refusals of an unsafe method.
ENVELOPE_RESPONSES: Final[tuple[tuple[str, str], ...]] = (
    ("500", "An unexpected failure. Nothing about the request is wrong that the caller can fix."),
    ("413", "The request body is over the size bound."),
)
UNSAFE_RESPONSES: Final[tuple[tuple[str, str], ...]] = (
    ("403", "The Origin or the CSRF token was refused."),
    ("429", "Too many attempts; the caller is over its budget for now."),
)
SESSION_RESPONSES: Final[tuple[tuple[str, str], ...]] = (("401", "No valid session: sign in and retry."),)
DATABASE_RESPONSES: Final[tuple[tuple[str, str], ...]] = (
    ("503", "The service is busy; the request may be retried shortly."),
)


def install(app: FastAPI, *, d: Deps) -> None:
    """Wrap the document the app generates, so the committed file and the served one are the same object."""
    generate = app.openapi

    def document() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        spec = generate()
        _declare(app, spec, d)
        app.openapi_schema = spec
        return spec

    app.openapi = document  # type: ignore[method-assign]


def _declare(app: FastAPI, spec: dict[str, Any], d: Deps) -> None:
    components = spec.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    components["securitySchemes"] = {
        SESSION_SCHEME: {
            "type": "apiKey", "in": "cookie", "name": COOKIE_NAME,
            "description": "The session cookie `POST /auth/login` sets and `POST /v1/logout` clears. The browser sends "
                           "it on every same-origin call; there is no bearer token.",
        },
        CSRF_SCHEME: {
            "type": "apiKey", "in": "header", "name": CSRF_HEADER_DECLARED,
            "description": f"Bound to the session and returned by `GET /v1/session`. Required on every unsafe method, "
                           f"together with an `Origin` from the configured list; the server reads it as "
                           f"`{CSRF_HEADER}`.",
        },
    }
    schemas[ERROR_SCHEMA] = ERROR_BODY
    _declare_report(schemas)

    guarded = _guarded_operations(app, d)
    for path, item in spec["paths"].items():
        # A path item also carries keys that are not operations (path-level `parameters`), so the methods are asked for
        # by name rather than filtered out of what is there.
        for method in [name for name in OPERATIONS if name in item]:
            _declare_operation(item[method], method=method.upper(), path=path,
                               guarded=(path, method.upper()) in guarded)
    _drop_unreferenced(spec, schemas)


def _guarded_operations(app: FastAPI, d: Deps) -> set[tuple[str, str]]:
    """The (path, method) pairs whose route resolves a principal: the session they need is the one declared."""
    guarded: set[tuple[str, str]] = set()
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not (_depends_on(route.dependant, d.principal_dep) or _depends_on(route.dependant, d.verify_principal_dep)):
            continue
        guarded.update((route.path, method.upper()) for method in route.methods or ())
    return guarded


def _depends_on(dependant: Any, call: Any) -> bool:
    """Whether this route's dependency tree reaches ``call``, wherever it sits in it."""
    pending = [dependant]
    while pending:
        node = pending.pop()
        if node.call is call:
            return True
        pending.extend(node.dependencies)
    return False


def _declare_operation(operation: dict[str, Any], *, method: str, path: str, guarded: bool) -> None:
    unsafe = method not in SAFE_METHODS
    if guarded:
        # A cookie scheme is one requirement; the CSRF header is a second one on an unsafe method, so both sit in one
        # requirement object (AND), not in two (OR).
        operation["security"] = [{SESSION_SCHEME: []}] if not unsafe else [{SESSION_SCHEME: [], CSRF_SCHEME: []}]
    else:
        # Said explicitly, not left out: an operation with no session requirement is a decision, and a client reading
        # the document needs to see that a probe or a sign-in route does not take a cookie.
        operation["security"] = []

    responses = operation["responses"]
    for status, description in ENVELOPE_RESPONSES:
        if status == "413" and "requestBody" not in operation:
            continue
        _ensure(responses, status, description)
    if unsafe:
        for status, description in UNSAFE_RESPONSES:
            _ensure(responses, status, description)
    if guarded or path.startswith("/auth/"):
        # Both reach a database connection: a guarded request through its dependency, a pre-session one inside the
        # route. The probes do not, which is why they answer from the process alone.
        for status, description in DATABASE_RESPONSES:
            _ensure(responses, status, description)
    if guarded:
        for status, description in SESSION_RESPONSES:
            _ensure(responses, status, description)

    _bind_error_body(responses)

    keyed = any(parameter.get("in") == "header" and parameter.get("name", "").lower() == KEY_HEADER.lower()
                for parameter in operation.get("parameters", []))
    for response in responses.values():
        headers = response.setdefault("headers", {})
        # Added to every answer by the request envelope, including the ones no route sees.
        headers[REQUEST_ID_HEADER] = {
            "description": "The id of this request, the same one a failure body carries and the log line records.",
            "schema": {"type": "string"},
        }
        if keyed:
            headers[REPLAYED_HEADER] = {
                "description": "`true` when this answer is the recorded result of the same key, replayed rather than "
                               "done again (ADR-026).",
                "schema": {"type": "string"},
            }


def _ensure(responses: dict[str, Any], status: str, description: str) -> None:
    """Declare an answer the envelope can give, unless the route already declared its own body for that status."""
    responses.setdefault(status, {"description": description})


def _bind_error_body(responses: dict[str, Any]) -> None:
    """Point every error answer at the one error body, keeping a body a route declared for itself."""
    for status, response in responses.items():
        if not status.startswith(("4", "5")):
            continue
        content = response.setdefault("content", {})
        declared = content.get("application/json", {}).get("schema")
        if declared is None or declared == {} or str(declared.get("$ref", "")).endswith("HTTPValidationError"):
            # The generator's own validation shape describes what FastAPI parses, not what the API answers: a refused
            # field comes back as `{code, message, request_id, retryable}` like every other failure (api/middleware.py).
            content["application/json"] = {"schema": dict(ERROR_REF)}
            if status == "422":
                response["description"] = ("The request was refused: a field is missing, malformed or out of range, or "
                                           "the request body is not JSON.")


def _declare_report(schemas: dict[str, Any]) -> None:
    """The report body, from the model that names the projection's keys, with its nested models beside it."""
    declared = TracexReport.model_json_schema(ref_template="#/components/schemas/{model}")
    nested = declared.pop("$defs", {})
    for schema in (declared, *nested.values()):
        _drop_defaults(schema)
    schemas.update(nested)
    schemas[REPORT_SCHEMA] = declared


def _drop_defaults(schema: dict[str, Any]) -> None:
    """No field of the report declares a default.

    A report is served as it was stored, so a field this builder added after the first reports were published is absent
    from an older body. A `default` in the schema tells a generated client the opposite: that the key is always there,
    and a reader may use it without checking. Without one, the field is optional in the generated type, which is what the
    route's own contract is.
    """
    for field in schema.get("properties", {}).values():
        field.pop("default", None)


def _drop_unreferenced(spec: dict[str, Any], schemas: dict[str, Any]) -> None:
    """Remove a component nothing reaches, so the document never offers a shape the API no longer answers.

    Reachability, not a mention count: the report's nested models are reached through the report component rather than
    from a path, so the walk follows the references inside each schema it keeps.
    """
    pending = _refs(spec["paths"])
    kept: set[str] = set()
    while pending:
        name = pending.pop()
        if name in kept or name not in schemas:
            continue
        kept.add(name)
        pending |= _refs(schemas[name])
    for name in [name for name in schemas if name not in kept]:
        del schemas[name]


def _refs(node: Any) -> set[str]:
    """Every component name this fragment of the document points at."""
    found: set[str] = set()
    pending = [node]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            ref = item.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                found.add(ref.rsplit("/", 1)[1])
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return found
