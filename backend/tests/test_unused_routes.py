"""Routes with no caller: the two this change answers, held to their answer.

An endpoint in the contract and in the generated types that no screen calls is dead surface a client has to carry, and a
verification history nobody shows is a record nobody reads. The history is read from the model connection screen; the
single-scan route is gone, because its three fields are a subset of the status route the workspace already polls.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import FastAPI

from tracex.api.deps import Deps
from tracex.api.routes import scans
from tracex.core.limits import repo_root

REPO = repo_root()
FRONTEND = REPO / "frontend" / "src"


def test_the_model_connection_screen_reads_the_verification_history() -> None:
    calls = [line for path in FRONTEND.rglob("*.ts*") for line in path.read_text(encoding="utf-8").splitlines()
             if "/history" in line and "model-connections" in line]
    assert calls, "nothing in the frontend asks for a connection's verification history"
    assert any(re.search(r"model-connections/\$\{[^}]+\}/history", line) for line in calls), calls


def test_the_single_scan_route_is_gone() -> None:
    nothing: Any = lambda *a, **k: None  # noqa: E731
    deps = Deps(engine=nothing, settings=nothing, limits=nothing, now=nothing, limiter=nothing, secret=b"",
                store=nothing, audit_denied=nothing, project_for=nothing, principal_dep=nothing, conn_dep=nothing,
                verify_principal_dep=nothing)
    app = FastAPI()
    scans.register(app, deps, None)
    paths = {route.path for route in app.routes}
    assert "/v1/projects/{project_id}/scans" in paths
    assert "/v1/projects/{project_id}/scans/{scan_id}" not in paths
