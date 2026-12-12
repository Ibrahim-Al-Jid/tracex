"""One resource, one module: the evidence page and one row of it are registered by the same place.

The list and the detail used to live in different modules, so a reader looking for the evidence endpoints found half of
them, and the authorization matrix had to spell the split out twice. This holds the two paths to the module that owns
them, by registering each module on a bare app and reading the paths it declares.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from tracex.api.deps import Deps
from tracex.api.routes import evidence, scans

LIST = "/v1/projects/{project_id}/scans/{scan_id}/evidence"
DETAIL = "/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}"


def stub_deps() -> Deps:
    """Registration reads the callables, never calls them, so a stub is enough to see what a module declares."""
    nothing: Any = lambda *a, **k: None  # noqa: E731
    return Deps(engine=nothing, settings=nothing, limits=nothing, now=nothing, limiter=nothing, secret=b"",
                store=nothing, audit_denied=nothing, project_for=nothing, principal_dep=nothing, conn_dep=nothing,
                verify_principal_dep=nothing)


def paths(module: Any, *extra: Any) -> set[str]:
    app = FastAPI()
    module.register(app, stub_deps(), *extra)
    return {route.path for route in app.routes}


def test_the_evidence_module_declares_the_page_and_the_row() -> None:
    declared = paths(evidence)
    assert LIST in declared and DETAIL in declared


def test_the_scan_module_no_longer_declares_a_second_evidence_route() -> None:
    assert DETAIL not in paths(scans, None)
