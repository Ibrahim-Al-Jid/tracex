"""BE-04.01: the owner path of every route, driven once, so no row is "authorized" only because nothing was asked.

``tests/test_authorization_matrix.py`` proves the refusing half of every row: 401 without a session, 404 for another
account's object, 403 without the Origin header or the CSRF token. This module proves the other half. One ordered walk
drives each route as the account that owns it, with a request the route is meant to accept, and records the answer.
Every walked row is then its own test, named after the route, so a failure names the route rather than a line in the
walk.

A few rows cannot be walked in one pass, because their normal path needs a second party the walk cannot stand up: a
GitHub App callback carrying a live state, a provider round trip, a reset token from the mail channel, a registration
by a trusted client. Those rows name the test that drives them, and ``test_every_route_is_either_walked_or_named``
holds the two sets to the policy table, so a route that is in neither fails. A new route therefore cannot arrive with
only its refusals proven.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from tests.test_api_flow import zip_bytes
from tests.test_authorization_matrix import (
    ORIGIN,
    SECRET,
    World,
    _id,
    _seed,
    matrix_db_url,  # noqa: F401  (the fixture the walk builds on)
)
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.secrets.store import LocalSecretStore
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.security.authz_matrix import POLICY
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter

PAYLOAD = zip_bytes({"walk/app.js": b"x = 1;\n"})

#: The smallest document the contract route accepts: JSON, and every reference inside it. The walk stores it against a
#: `url` asset, which is what a contract describes, and reads back a 201.
CONTRACT = b'{"openapi": "3.0.3", "info": {"title": "walk", "version": "1"}, "paths": {}}'

#: What each walked route answers the account that owns it. Every value here was read off a run of this module
#: against the tree it was committed on; none of them is a guess, and a route whose answer changes fails this table.
EXPECTED: dict[tuple[str, str], int] = {
    # Public
    ("GET", "/v1/health"): 200,
    ("GET", "/v1/health/live"): 200,
    ("GET", "/v1/health/ready"): 200,
    ("GET", "/v1/openapi.json"): 200,
    # Before a session exists
    ("POST", "/auth/register"): 201,
    # 204 by design, with the cookie and an empty body: see tests/test_auth_login_response.py for why not a 200.
    ("POST", "/auth/login"): 204,
    ("POST", "/auth/password-reset/request"): 202,
    # Session and account
    ("GET", "/v1/session"): 200,
    ("GET", "/v1/account"): 200,
    ("PATCH", "/v1/account"): 200,
    ("PUT", "/v1/account/default-model"): 200,
    ("GET", "/v1/account/code-sharing"): 200,
    ("PUT", "/v1/account/code-sharing"): 200,
    ("POST", "/v1/logout"): 204,
    # Projects
    ("POST", "/v1/projects"): 201,
    ("GET", "/v1/projects"): 200,
    ("GET", "/v1/projects/{project_id}"): 200,
    ("PATCH", "/v1/projects/{project_id}"): 200,
    ("DELETE", "/v1/projects/{project_id}"): 202,
    ("POST", "/v1/projects/{project_id}/restore"): 200,
    ("PUT", "/v1/projects/{project_id}/findings/{finding_id}/override"): 200,
    # Assets, uploads and artifacts
    ("POST", "/v1/projects/{project_id}/assets"): 201,
    ("PATCH", "/v1/projects/{project_id}/assets/{asset_id}"): 200,
    ("POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts"): 201,
    ("GET", "/v1/projects/{project_id}/assets"): 200,
    ("GET", "/v1/projects/{project_id}/artifacts"): 200,
    ("GET", "/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory"): 200,
    ("POST", "/v1/projects/{project_id}/upload-intents"): 201,
    ("PUT", "/v1/projects/{project_id}/upload-intents/{intent_id}/content"): 204,
    ("POST", "/v1/projects/{project_id}/artifacts/finalize"): 201,
    ("POST", "/v1/projects/{project_id}/assets/{asset_id}/policies"): 201,
    ("POST", "/v1/projects/{project_id}/assets/{asset_id}/observations"): 201,
    # 201 on a first record; the same pair re-verified answers 200 (tests/test_artifact_link_route.py).
    ("POST", "/v1/projects/{project_id}/artifact-links"): 201,
    # Scans
    ("POST", "/v1/projects/{project_id}/scans"): 202,
    ("GET", "/v1/projects/{project_id}/scans"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/status"): 200,
    ("POST", "/v1/projects/{project_id}/scans/{scan_id}/cancel"): 202,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/report"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/report.pdf"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/report.sarif"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/export"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/evidence"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/findings"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}"): 200,
    ("PUT", "/v1/projects/{project_id}/findings/{finding_id}/disposition"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/tools"): 200,
    ("GET", "/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output"): 200,
    # Model connections
    ("GET", "/v1/model-connections"): 200,
    ("POST", "/v1/model-connections"): 201,
    ("GET", "/v1/model-connections/providers"): 200,
    ("POST", "/v1/model-connections/{connection_id}/rotate"): 200,
    ("GET", "/v1/model-connections/{connection_id}/models"): 200,
    ("GET", "/v1/model-connections/{connection_id}/history"): 200,
    ("DELETE", "/v1/model-connections/{connection_id}"): 204,
    # GitHub
    ("GET", "/v1/github/installations"): 200,
    ("GET", "/v1/github/available-installations"): 200,
    ("GET", "/v1/github/installations/{github_connection_id}/repositories"): 200,
    ("GET", "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/refs"): 200,
    ("GET", "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/resolve"): 200,
    ("POST", "/v1/projects/{project_id}/github-intakes"): 201,
}

#: Rows whose normal path needs a second party this module cannot stand up, and the test that does drive them.
COVERED_ELSEWHERE: dict[tuple[str, str], str] = {
    # The list the panel reads back through: the BE-04 walk drives the write path, and the route's own tests cover
    # the page it answers.
    ("GET", "/v1/projects/{project_id}/artifact-links"):
        "tests/test_artifact_link_route.py::test_a_recorded_link_is_listed_with_the_verdict_the_row_holds",
    ("GET", "/v1/projects/{project_id}/assets/{asset_id}/observations"):
        "tests/test_observation_import.py::test_the_list_answers_a_page_of_what_was_imported_without_the_content",
    ("GET", "/v1/projects/{project_id}/assets/{asset_id}/policies"):
        "tests/test_policy_route.py::test_the_policy_versions_of_an_asset_are_listed_with_the_create_route_s_own_shape",
    ("GET", "/v1/github/install/start"):
        "tests/test_github_install_flow.py::test_start_sends_the_browser_to_github_with_a_state_this_session_keeps",
    ("GET", "/v1/github/install/callback"):
        "tests/test_github_install_flow.py::test_the_callback_registers_the_installation_and_returns_to_the_intake_screen",
    ("POST", "/v1/github/installations"):
        "tests/test_github_installations.py::test_register_list_and_repositories",
    ("POST", "/v1/model-connections/{connection_id}/verify"):
        "tests/test_api_extra.py::test_connection_never_returns_or_logs_the_key",
    ("POST", "/auth/password-reset/confirm"):
        "tests/test_auth_password.py::test_reset_flow_sets_password_revokes_sessions_clears_lock_and_token_is_single_use",
}

WALKED = [p for p in POLICY if (p.method, p.path) not in COVERED_ELSEWHERE]
NAMED = [p for p in POLICY if (p.method, p.path) in COVERED_ELSEWHERE]


@pytest.fixture(scope="module")
def walk_world(matrix_db_url: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:  # noqa: F811
    """The matrix world, built once: the walk is one ordered sequence, so it cannot be rebuilt per test."""
    tmp_path = tmp_path_factory.mktemp("be04-walk")
    engine: Engine = create_engine(matrix_db_url)
    limiter = RateLimiter({action: (100_000, 0.001) for action in DEFAULT_RULES})
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    secrets = LocalSecretStore(settings.secret_store_dir, settings.require_session_secret())
    store = LocalObjectStore(tmp_path / "obj")
    app: FastAPI = create_app(
        engine, settings, load_limits(), clock=lambda: NOW, limiter=limiter,
        store=store, secrets=secrets,
        github=StubGitHubClient({"188919860": [Repository(1, "owner/repo", True, "main")]},
                                commits={("owner/repo", "HEAD"): "b" * 40},
                                archives={("owner/repo", "b" * 40): zip_bytes({"owner-repo-bbbbbbb/a.js": b"x = 1;\n"})}))
    ids, tokens = _seed(engine, secrets.put("be04-walk-key"), store)
    try:
        yield World(engine=engine, app=app, ids=ids, tokens=tokens)
    finally:
        engine.dispose()


def _field(response: Any, key: str) -> str:
    """The id a create answered, or a failure that carries the status and the body that came back instead."""
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    assert key in body, f"{response.request.method} {response.request.url.path} answered {response.status_code}: {response.text[:400]}"
    return str(body[key])


def _run_walk(w: World) -> dict[tuple[str, str], int]:
    """Every walked row, once, in an order where each request's preconditions already exist."""
    ids = w.ids
    fmt: dict[str, str] = {
        "project_id": ids["project"], "asset_id": ids["asset"], "artifact_version_id": ids["artifact_version"],
        "scan_id": ids["scan"], "evidence_id": ids["evidence"], "finding_id": ids["finding"],
        "tool_run_id": ids["tool_run"],
        "intent_id": ids["intent"], "connection_id": ids["connection"],
        "github_connection_id": ids["github_connection"], "owner": "owner", "name": "repo",
    }
    recorded: dict[tuple[str, str], int] = {}
    owner = w.client("a")
    anonymous = TestClient(w.app, base_url=ORIGIN)

    def send(client: TestClient, method: str, template: str, *, who: str | None = "a",
             body: dict[str, Any] | None = None, content: bytes | None = None,
             params: dict[str, str] | None = None,
             overrides: dict[str, str] | None = None) -> Any:
        url = template.format(**{**fmt, **(overrides or {})})
        headers: dict[str, str] = w.headers(who) if who is not None else {"Origin": ORIGIN}
        if method != "GET":
            headers["Idempotency-Key"] = f"be04-walk-{len(recorded):03d}"
        kwargs: dict[str, Any] = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        if content is not None:
            kwargs["content"] = content
        if params is not None:
            kwargs["params"] = params
        response = client.request(method, url, **kwargs)
        recorded[(method, template)] = response.status_code
        return response

    # Public, no session.
    for path in ("/v1/health", "/v1/health/live", "/v1/health/ready", "/v1/openapi.json"):
        send(anonymous, "GET", path, who=None)

    # Before a session exists: a real registration, then a real sign-in with the password it set.
    password = "walk-password-0001"
    send(anonymous, "POST", "/auth/register", who=None, body={"email": "walk@x.test", "password": password})
    send(anonymous, "POST", "/auth/login", who=None, body={"email": "walk@x.test", "password": password})
    send(anonymous, "POST", "/auth/password-reset/request", who=None, body={"email": "walk@x.test"})

    # Reads, on the account's own seeded project.
    for template in ("/v1/session", "/v1/account", "/v1/account/code-sharing", "/v1/projects",
                     "/v1/projects/{project_id}", "/v1/projects/{project_id}/assets",
                     "/v1/projects/{project_id}/artifacts",
                     "/v1/projects/{project_id}/artifacts/{artifact_version_id}/inventory",
                     "/v1/projects/{project_id}/scans",
                     "/v1/projects/{project_id}/scans/{scan_id}/status",
                     "/v1/projects/{project_id}/scans/{scan_id}/report",
                     "/v1/projects/{project_id}/scans/{scan_id}/report.pdf",
                     "/v1/projects/{project_id}/scans/{scan_id}/report.sarif",
                     "/v1/projects/{project_id}/scans/{scan_id}/export",
                     "/v1/projects/{project_id}/scans/{scan_id}/evidence",
                     "/v1/projects/{project_id}/scans/{scan_id}/evidence/{evidence_id}",
                     "/v1/projects/{project_id}/scans/{scan_id}/findings",
                     "/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}",
                     "/v1/projects/{project_id}/scans/{scan_id}/tools",
                     "/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output",
                     "/v1/model-connections", "/v1/model-connections/providers",
                     "/v1/model-connections/{connection_id}/models",
                     "/v1/model-connections/{connection_id}/history",
                     "/v1/github/installations", "/v1/github/available-installations",
                     "/v1/github/installations/{github_connection_id}/repositories",
                     "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/refs",
                     "/v1/github/installations/{github_connection_id}/repositories/{owner}/{name}/resolve"):
        send(owner, "GET", template)

    # A project of the walk's own, so the mutations below do not disturb the seeded reads above.
    project = _field(send(owner, "POST", "/v1/projects", body={"name": "walk project"}), "id")
    send(owner, "PATCH", "/v1/projects/{project_id}", body={"name": "walk project renamed"},
         overrides={"project_id": project})
    asset = _field(send(owner, "POST", "/v1/projects/{project_id}/assets", body={"identifier": "repo"},
                        overrides={"project_id": project}), "id")
    send(owner, "PATCH", "/v1/projects/{project_id}/assets/{asset_id}", body={"exposure": "internet"},
         overrides={"project_id": project, "asset_id": asset})
    # A contract describes an API, so the walk declares a `url` asset for it and stores the document against that one.
    api_asset = _field(send(owner, "POST", "/v1/projects/{project_id}/assets",
                            body={"kind": "url", "identifier": "https://api.walk.test/openapi.json"},
                            overrides={"project_id": project}), "id")
    left_contract = send(owner, "POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts", content=CONTRACT,
                         params={"label": "walk contract"}, overrides={"project_id": project, "asset_id": api_asset})
    # A second API asset, so the link below has two stored versions in one project to name.
    second_api = _field(send(owner, "POST", "/v1/projects/{project_id}/assets",
                             body={"kind": "url", "identifier": "https://api2.walk.test/openapi.json"},
                             overrides={"project_id": project}), "id")
    right_contract = send(owner, "POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts", content=CONTRACT,
                          params={"label": "walk contract two"},
                          overrides={"project_id": project, "asset_id": second_api})
    send(owner, "POST", "/v1/projects/{project_id}/artifact-links",
         body={"left_artifact_version_id": _field(left_contract, "id"),
               "right_artifact_version_id": _field(right_contract, "id"),
               "left_digest": left_contract.json()["digest"], "right_digest": right_contract.json()["digest"]},
         overrides={"project_id": project})
    # A policy asset, so the policy route has the one kind of asset it stores against.
    policy_asset = _field(send(owner, "POST", "/v1/projects/{project_id}/assets",
                               body={"kind": "policy", "identifier": "walk-policy"},
                               overrides={"project_id": project}), "id")
    send(owner, "POST", "/v1/projects/{project_id}/assets/{asset_id}/policies", content=b'{"version": 1}',
         params={"label": "walk policy"}, overrides={"project_id": project, "asset_id": policy_asset})
    send(owner, "POST", "/v1/projects/{project_id}/assets/{asset_id}/observations",
         body={"records": [{"source": "walk", "captured_at": "2026-12-20T10:00:00+00:00", "environment": "production",
                            "content": {"hosts": ["a"]}}]},
         overrides={"project_id": project, "asset_id": policy_asset})
    intent = _field(send(owner, "POST", "/v1/projects/{project_id}/upload-intents",
                         body={"asset_id": asset, "expected_size": len(PAYLOAD),
                               "expected_digest": hashlib.sha256(PAYLOAD).hexdigest()},
                         overrides={"project_id": project}), "id")
    send(owner, "PUT", "/v1/projects/{project_id}/upload-intents/{intent_id}/content", content=PAYLOAD,
         overrides={"project_id": project, "intent_id": intent})
    send(owner, "POST", "/v1/projects/{project_id}/artifacts/finalize", body={"intent_id": intent},
         overrides={"project_id": project})
    scan = _field(send(owner, "POST", "/v1/projects/{project_id}/scans", body={"asset_id": asset},
                       overrides={"project_id": project}), "scan_id")
    send(owner, "POST", "/v1/projects/{project_id}/scans/{scan_id}/cancel", overrides={"project_id": project,
                                                                                      "scan_id": scan})
    # An owner override on the seeded project's own finding, and a GitHub intake of the granted repository.
    send(owner, "PUT", "/v1/projects/{project_id}/findings/{finding_id}/override",
         body={"priority": "P3", "reason": "walk"})
    send(owner, "PUT", "/v1/projects/{project_id}/findings/{finding_id}/disposition",
         body={"state": "false_positive", "reason": "walk: the rule read a fixture, not a secret"})
    send(owner, "POST", "/v1/projects/{project_id}/github-intakes",
         body={"asset_id": ids["asset"], "github_connection_id": ids["github_connection"], "repository": "owner/repo"})
    # Account settings, then a connection's whole life, then the project's deletion and the sign-out, which ends
    # the session the walk used and so comes last.
    send(owner, "PUT", "/v1/account/code-sharing", body={"share_code_with_models": True})
    send(owner, "PATCH", "/v1/account", body={"name": "Walk Account", "username": "walk-user"})
    send(owner, "PUT", "/v1/account/default-model", body={"preference": None})
    connection = _field(send(owner, "POST", "/v1/model-connections",
                             body={"provider": "fake", "api_key": "walk-key-0001"}), "id")
    send(owner, "POST", "/v1/model-connections/{connection_id}/rotate", body={"api_key": "walk-key-0002"},
         overrides={"connection_id": connection})
    send(owner, "DELETE", "/v1/model-connections/{connection_id}", overrides={"connection_id": connection})
    send(owner, "DELETE", "/v1/projects/{project_id}", overrides={"project_id": project})
    send(owner, "POST", "/v1/projects/{project_id}/restore", overrides={"project_id": project})
    send(owner, "POST", "/v1/logout")
    return recorded


@pytest.fixture(scope="module")
def walk(walk_world: World) -> dict[tuple[str, str], int]:
    return _run_walk(walk_world)


def test_every_route_is_either_walked_or_named() -> None:
    """The table and this module cover the policy exactly: nothing is left with only its refusals proven."""
    walked = {(p.method, p.path) for p in WALKED}
    named = {(p.method, p.path) for p in NAMED}
    assert not walked & named, "a row is both walked and named"
    assert walked | named == {(p.method, p.path) for p in POLICY}
    assert set(EXPECTED) == walked, "a walked row has no expected answer, or an expected answer has no row"
    assert set(COVERED_ELSEWHERE) == named, "a named row names no test, or a named test has no row"


def test_every_named_test_exists() -> None:
    """Each reference is a real test in this tree, not a note that has drifted: parsed, not imported."""
    here = Path(__file__).parent
    for row, reference in COVERED_ELSEWHERE.items():
        module_path, _, function = reference.partition("::")
        source = here.parent / module_path
        assert source.exists(), f"{row} names {module_path}, which is not in the tree"
        functions = {node.name for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
                     if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)}
        assert function in functions, f"{row} names {reference}, which is not defined in that module"


@pytest.mark.parametrize("policy", WALKED, ids=_id)
def test_the_owner_path_answers_what_the_route_declares(walk: dict[tuple[str, str], int], policy: Any) -> None:
    assert walk[(policy.method, policy.path)] == EXPECTED[(policy.method, policy.path)]
