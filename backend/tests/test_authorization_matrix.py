"""A5: every route held to the authorization matrix.

Each test walks the rows of ``tracex.security.authz_matrix`` and asks the running application for the answer the
row promises: 401 with no session, with an expired session and with a revoked one; 404 for another account's
object, with the same body a nonexistent object gets; 403 for a mutation without the Origin header or the CSRF
token; and the same answer when a read is repeated or the page is reloaded.
"""
from __future__ import annotations

import importlib.util
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from tests.conftest import alembic_config
from tests.helpers import seed_report
from tests.test_api_flow import zip_bytes
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.engine import checkpoints
from tracex.infrastructure.secrets.store import LocalSecretStore
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.modules.identity import sessions
from tracex.security.authz_matrix import (
    ACCOUNT,
    NO_SCOPE,
    POLICY,
    PRE_SESSION,
    PUBLIC,
    RoutePolicy,
    declared,
    drift,
)
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

SPEC = importlib.util.spec_from_file_location(
    "export_authorization_matrix", Path(__file__).parents[1] / "scripts" / "export_authorization_matrix.py"
)
export = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(export)  # type: ignore[union-attr]

ORIGIN = "https://localhost"
TOOL_TEXT = '{"results": [{"check_id": "tracex.wk-001.x", "path": "settings.py"}]}'
SECRET = "m" * 40

ACCOUNT_ROWS = [p for p in POLICY if p.access == ACCOUNT]
SCOPED_ROWS = [p for p in POLICY if p.scope != NO_SCOPE]
MUTATIONS = [p for p in ACCOUNT_ROWS if p.mutating]

#: Reads whose answer is meant to differ between two calls. Starting an install issues a fresh state every time and
#: the callback spends it, so neither can answer the same body twice; every other read must. They are still checked as
#: account reads (401 without a session), just not for a stable body.
VOLATILE_READS = {("GET", "/v1/github/install/start"), ("GET", "/v1/github/install/callback")}
READS = [p for p in POLICY if not p.mutating and (p.method, p.path) not in VOLATILE_READS]
PRE_SESSION_ROWS = [p for p in POLICY if p.access == PRE_SESSION]
PUBLIC_ROWS = [p for p in POLICY if p.access == PUBLIC]

# One id per row, so a failing parametrisation names the route it is about.
def _id(p: RoutePolicy) -> str:
    return f"{p.method} {p.path}"


@dataclass
class World:
    engine: Engine
    app: FastAPI
    ids: dict[str, str]
    tokens: dict[str, str]

    def client(self, who: str) -> TestClient:
        client = TestClient(self.app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, self.tokens[who])
        return client

    def headers(self, who: str, *, origin: str | None = ORIGIN, csrf: str = "valid") -> dict[str, str]:
        out: dict[str, str] = {}
        if origin is not None:
            out["Origin"] = origin
        if csrf == "valid":
            out["X-CSRF-Token"] = csrf_for(SECRET.encode(), hash_token(self.tokens[who]))
        elif csrf == "bad":
            out["X-CSRF-Token"] = "0" * 64
        return out


# --- the world each row is exercised against ---------------------------------------------------------------


def _seed_project(c: Connection, account_id: Any, name: str, prefix: str) -> dict[str, str]:
    p = c.execute(text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id"), {"a": account_id, "n": name}).scalar_one()
    asset = c.execute(
        text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source','repo') RETURNING id"), {"p": p}).scalar_one()
    artifact = c.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:s,'zip','upload') RETURNING id"),
        {"p": p, "s": asset}).scalar_one()
    version = c.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
             "VALUES (:p,:a,:k,'v1',:d,10) RETURNING id"),
        {"p": p, "a": artifact, "k": f"projects/{p}/seed-{name}.zip", "d": "a" * 64}).scalar_one()
    review = c.execute(
        text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
             "VALUES (:p,'digest','seed-key-0001',:a) RETURNING id"),
        {"p": p, "a": account_id}).scalar_one()
    run = c.execute(
        text("INSERT INTO review_runs(project_id,review_id,state,started_at,ended_at) VALUES (:p,:r,'completed',:t,:t) RETURNING id"),
        {"p": p, "r": review, "t": NOW}).scalar_one()
    scope = c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:s) RETURNING id"),
                      {"p": p, "r": run, "s": asset}).scalar_one()
    evidence = c.execute(
        text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,provenance,source_kind) "
             "VALUES (:p,:r,:s,:v,CAST(:l AS jsonb),:d,CAST('{}' AS jsonb),'source') RETURNING id"),
        {"p": p, "r": run, "s": scope, "v": version, "l": json.dumps({"file": "src/app.js", "line": 3}), "d": "b" * 64}).scalar_one()
    finding = c.execute(
        text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) VALUES (:p,1,:f,'WK-001') RETURNING id"),
        {"p": p, "f": f"fingerprint-{name}"}).scalar_one()
    occurrence = c.execute(
        text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state) "
             "VALUES (:p,:f,:r,:s,'validated') RETURNING id"),
        {"p": p, "f": finding, "r": run, "s": scope}).scalar_one()
    c.execute(
        text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,score,severity,confidence,priority,rationale) "
             "VALUES (:p,:o,'policy-1',7.5,'high','high','P1','seed')"),
        {"p": p, "o": occurrence})
    seed_report(c, p, run, {"schema_version": "report-1", "scan_id": str(review), "findings": []})
    c.execute(
        text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,eligible_count,reviewed_count) "
             "VALUES (:p,:r,:s,'cwe-614','executed',3,3)"),
        {"p": p, "r": run, "s": scope})
    intent = c.execute(
        text("INSERT INTO upload_intents(project_id,asset_id,created_by,artifact_kind,object_key,expected_digest,expected_size,expires_at) "
             "VALUES (:p,:s,:a,'zip',:k,:d,7,:e) RETURNING id"),
        {"p": p, "s": asset, "a": account_id, "k": f"projects/{p}/uploads/seed-{name}.zip", "d": "a" * 64,
         "e": NOW + timedelta(seconds=600)}).scalar_one()
    stage = c.execute(
        text("INSERT INTO stage_runs(project_id,run_id,stage_id,state) VALUES (:p,:r,'static_analysis','completed') "
             "RETURNING id"), {"p": p, "r": run}).scalar_one()
    tool_run = c.execute(
        text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
             "VALUES (:p,:r,:s,'semgrep','1','digest','completed') RETURNING id"),
        {"p": p, "r": run, "s": stage}).scalar_one()
    return {
        f"{prefix}project": str(p), f"{prefix}asset": str(asset), f"{prefix}artifact_version": str(version),
        f"{prefix}scan": str(review), f"{prefix}evidence": str(evidence), f"{prefix}finding": str(finding),
        f"{prefix}run": str(run), f"{prefix}intent": str(intent), f"{prefix}tool_run": str(tool_run),
    }


def _seed(engine: Engine, model_secret_ref: str,
          store: LocalObjectStore | None = None) -> tuple[dict[str, str], dict[str, str]]:
    with engine.begin() as c:
        c.execute(text("TRUNCATE TABLE accounts CASCADE"))
        a = c.execute(text("INSERT INTO accounts(email) VALUES ('owner@x.test') RETURNING id")).scalar_one()
        b = c.execute(text("INSERT INTO accounts(email) VALUES ('other@x.test') RETURNING id")).scalar_one()
        ids: dict[str, str] = {"account_a": str(a), "account_b": str(b)}
        ids.update(_seed_project(c, a, "main", ""))
        ids.update(_seed_project(c, a, "second", "second_"))
        connection = c.execute(
            text("INSERT INTO model_connections(account_id,provider,secret_ref,status) "
                 "VALUES (:a,'fake',:secret,'ready') RETURNING id"),
            {"a": a, "secret": model_secret_ref}).scalar_one()
        ids["connection"] = str(connection)
        ids["github_connection"] = str(c.execute(
            text("INSERT INTO github_connections(account_id,install_id,permissions,state) "
                 "VALUES (:a,'188919860','{}'::jsonb,'active') RETURNING id"), {"a": a}).scalar_one())
        revoked_token = sessions.create_session(c, a, NOW, 3600)
        sessions.revoke(c, hash_token(revoked_token), NOW)
        tokens = {
            "a": sessions.create_session(c, a, NOW, 3600),
            "b": sessions.create_session(c, b, NOW, 3600),
            "expired": sessions.create_session(c, a, NOW - timedelta(seconds=7200), 3600),
            "revoked": revoked_token,
        }
    # The tool-output route serves the bytes a run kept, so a world built here keeps some: a route exercised on its
    # 404 alone would only prove that two 404s differ in their request id.
    if store is not None:
        with engine.begin() as c:
            checkpoints.store_raw_output(c, store, project_id=ids["project"], run_id=ids["run"],
                                         tool_run_id=ids["tool_run"], tool_id="semgrep", raw_output=TOOL_TEXT)
    return ids, tokens


@pytest.fixture(scope="module")
def matrix_db_url(pg_admin_url: str) -> Iterator[str]:
    """One migrated database for this module; each test truncates and seeds it, which keeps the matrix fast."""
    name = "tx_authz_" + uuid.uuid4().hex[:10]
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(pg_admin_url).set(database=name).render_as_string(hide_password=False)
    command.upgrade(alembic_config(url), "head")
    try:
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture()
def world(matrix_db_url: str, tmp_path: Path) -> Iterator[World]:
    engine = create_engine(matrix_db_url)
    # Generous buckets: this suite is about authorization, and rate limits have their own tests.
    limiter = RateLimiter({action: (100_000, 0.001) for action in DEFAULT_RULES})
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    secrets = LocalSecretStore(settings.secret_store_dir, settings.require_session_secret())
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(engine, settings, load_limits(), clock=lambda: NOW, limiter=limiter,
                     store=store, secrets=secrets,
                     github=StubGitHubClient({"188919860": [Repository(1, "owner/repo", True, "main")]},
                                             commits={("owner/repo", "HEAD"): "b" * 40},
                                             archives={("owner/repo", "b" * 40): zip_bytes({"owner-repo-bbbbbbb/a.js": b"x = 1;\n"})}))
    ids, tokens = _seed(engine, secrets.put("authz-test-key"), store)
    try:
        yield World(engine=engine, app=app, ids=ids, tokens=tokens)
    finally:
        engine.dispose()


# --- requests, one per row --------------------------------------------------------------------------------


def _path_values(world: World) -> dict[str, str]:
    i = world.ids
    return {
        "project_id": i["project"],
        "scan_id": i["scan"],
        "asset_id": i["asset"],
        "artifact_version_id": i["artifact_version"],
        "evidence_id": i["evidence"],
        "finding_id": i["finding"],
        "tool_run_id": i["tool_run"],
        "intent_id": i["intent"],
        "connection_id": i["connection"],
        "github_connection_id": i["github_connection"],
        # The GitHub resolution routes name the repository in the path; the stub grants owner/repo.
        "owner": "owner",
        "name": "repo",
    }


def _body(world: World, policy: RoutePolicy) -> dict[str, Any] | None:
    i = world.ids
    bodies: dict[tuple[str, str], dict[str, Any]] = {
        ("POST", "/auth/register"): {"email": "newcomer@x.test", "password": "correct-horse-battery"},
        ("POST", "/auth/login"): {"email": "owner@x.test", "password": "not-the-password"},
        ("POST", "/auth/password-reset/request"): {"email": "owner@x.test"},
        ("POST", "/auth/password-reset/confirm"): {"token": "not-a-token", "new_password": "correct-horse-battery"},
        ("POST", "/v1/projects"): {"name": "created by the matrix"},
        ("PATCH", "/v1/projects/{project_id}"): {"name": "renamed by the matrix"},
        ("POST", "/v1/projects/{project_id}/assets"): {"identifier": "second"},
        ("PATCH", "/v1/projects/{project_id}/assets/{asset_id}"): {"exposure": "internet"},
        ("POST", "/v1/projects/{project_id}/upload-intents"): {"asset_id": i["asset"], "expected_size": 7, "expected_digest": "a" * 64},
        ("POST", "/v1/projects/{project_id}/artifacts/finalize"): {"intent_id": i["intent"]},
        # The same version twice, so the row answers 422 once the gate has passed: the matrix is proving the gate,
        # not the verdict, and a body that names one version twice cannot write anything in any variant.
        ("POST", "/v1/projects/{project_id}/artifact-links"): {
            "left_artifact_version_id": i["artifact_version"], "right_artifact_version_id": i["artifact_version"],
            "left_digest": "a" * 64, "right_digest": "a" * 64},
        ("POST", "/v1/projects/{project_id}/scans"): {"asset_id": i["asset"]},
        ("POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts"):
            {"openapi": "3.0.3", "info": {"title": "matrix", "version": "1"}, "paths": {}},
        ("POST", "/v1/projects/{project_id}/assets/{asset_id}/observations"): {
            "records": [{"source": "matrix", "captured_at": "2026-12-20T10:00:00+00:00", "environment": "production",
                         "content": {"n": 1}}]},
        ("PUT", "/v1/projects/{project_id}/findings/{finding_id}/override"): {"priority": "P3", "reason": "matrix override"},
        ("PUT", "/v1/projects/{project_id}/findings/{finding_id}/disposition"):
            {"state": "accepted_risk", "reason": "matrix disposition", "expires_at": "2027-01-01T00:00:00+00:00"},
        ("POST", "/v1/projects/{project_id}/github-intakes"): {
            "asset_id": i["asset"], "github_connection_id": i["github_connection"], "repository": "owner/repo"},
        ("PUT", "/v1/account/code-sharing"): {"share_code_with_models": True},
        ("PATCH", "/v1/account"): {"name": "Matrix Account", "username": "matrix-user"},
        ("PUT", "/v1/account/default-model"): {"preference": None},
        ("POST", "/v1/github/installations"): {"installation_id": "188919860"},
        ("POST", "/v1/model-connections"): {"provider": "fake", "api_key": "matrix-key-0001"},
        ("POST", "/v1/model-connections/{connection_id}/rotate"): {"api_key": "matrix-key-rotated-0001"},
    }
    return bodies.get((policy.method, policy.path))


def _query(policy: RoutePolicy) -> dict[str, str]:
    """The query parameters a row's request needs, by row. Empty for every row that takes none.

    A table rather than a branch, so the next row with a required query parameter declares it here instead of the
    helper growing a special case. ``label`` on the contract route is the only required query parameter the API has.
    """
    queries: dict[tuple[str, str], dict[str, str]] = {
        ("POST", "/v1/projects/{project_id}/assets/{asset_id}/contracts"): {"label": "matrix contract"},
        ("POST", "/v1/projects/{project_id}/assets/{asset_id}/policies"): {"label": "matrix policy"},
    }
    return queries.get((policy.method, policy.path), {})


def _extra_headers(policy: RoutePolicy) -> dict[str, str]:
    # Every side-effect mutation requires an Idempotency-Key (ADR-026), so the matrix sends one on every mutating
    # row. It is per row, and the database is truncated between tests, so no case can replay another's response.
    if policy.mutating:
        return {"Idempotency-Key": f"authz-{policy.method.lower()}-{policy.path}"[:120]}
    return {}


def call(world: World, policy: RoutePolicy, variant: str = "own") -> tuple[str, dict[str, Any]]:
    """The request for one row. ``variant`` swaps the ids: unknown (never existed), malformed, or gate (own
    project, unknown child), which is how the suite separates "the gate passed" from "the object exists"."""
    values = _path_values(world)
    if variant == "unknown":
        values = {key: str(uuid.uuid4()) for key in values}
    elif variant == "malformed":
        values = {key: "not-a-uuid" for key in values}
    elif variant == "gate":
        values = {key: value if key == "project_id" else str(uuid.uuid4()) for key, value in values.items()}
    kwargs: dict[str, Any] = {}
    body = _body(world, policy)
    if body is not None:
        kwargs["json"] = body
    if (policy.method, policy.path) in (
            ("PUT", "/v1/projects/{project_id}/upload-intents/{intent_id}/content"),
            ("POST", "/v1/projects/{project_id}/assets/{asset_id}/policies")):
        kwargs["content"] = b"payload"
    params = _query(policy)
    if params:
        kwargs["params"] = params
    extra = _extra_headers(policy)
    if extra:
        kwargs["headers"] = extra
    return policy.path.format(**values), kwargs


def _request(world: World, policy: RoutePolicy, who: str | None = None, *, variant: str = "own",
             origin: str | None = ORIGIN, csrf: str = "valid",
             params: dict[str, str] | None = None) -> Any:
    url, kwargs = call(world, policy, variant)
    if params:
        kwargs["params"] = {**kwargs.get("params", {}), **params}
    headers = dict(kwargs.pop("headers", {}))
    if who is None:
        if origin is not None:
            headers["Origin"] = origin
        client = TestClient(world.app, base_url=ORIGIN)
    else:
        headers.update(world.headers(who, origin=origin, csrf=csrf))
        client = world.client(who)
    return client.request(policy.method, url, headers=headers, **kwargs)


# --- the matrix itself ------------------------------------------------------------------------------------


def test_matrix_covers_every_registered_route(world: World) -> None:
    assert drift(world.app) == []


def test_generated_document_is_current() -> None:
    document = export.DOC.read_text()
    assert export.splice(document, export.render()) == document


@pytest.mark.parametrize("policy", POLICY, ids=_id)
def test_every_row_has_a_request(world: World, policy: RoutePolicy) -> None:
    url, _ = call(world, policy)
    assert "{" not in url and url.startswith("/")


@pytest.mark.parametrize("policy", PUBLIC_ROWS, ids=_id)
def test_public_routes_answer_without_a_session(world: World, policy: RoutePolicy) -> None:
    assert _request(world, policy).status_code == 200


@pytest.mark.parametrize("policy", ACCOUNT_ROWS, ids=_id)
def test_account_route_requires_a_session(world: World, policy: RoutePolicy) -> None:
    r = _request(world, policy)
    assert r.status_code == 401
    assert r.json()["code"] == "unauthenticated"
    assert set(r.json()) == {"code", "message", "request_id", "retryable"}


@pytest.mark.parametrize("who", ["expired", "revoked"])
@pytest.mark.parametrize("policy", ACCOUNT_ROWS, ids=_id)
def test_invalid_session_is_rejected_everywhere(world: World, policy: RoutePolicy, who: str) -> None:
    r = _request(world, policy, who)
    assert r.status_code == 401
    assert r.json()["code"] == "unauthenticated"


def test_the_provider_list_is_what_the_catalogue_defines(world: World) -> None:
    """The list a form offers and the list the gateway dispatches to are one list."""
    from tracex.agents.models.selector import ModelSelector

    listed = _request(world, declared()[("GET", "/v1/model-connections/providers")], "a")
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == sorted(ModelSelector.load().profiles)


@pytest.mark.parametrize("policy", SCOPED_ROWS, ids=_id)
def test_cross_account_is_404_and_indistinguishable(world: World, policy: RoutePolicy) -> None:
    foreign = _request(world, policy, "b")
    assert foreign.status_code == 404
    assert foreign.json()["code"] == "not_found"
    # The same answer an id that never existed gets: no enumeration of other accounts' objects.
    missing = _request(world, policy, "a", variant="unknown")
    assert missing.status_code == foreign.status_code
    assert missing.json()["code"] == foreign.json()["code"]
    assert missing.json()["message"] == foreign.json()["message"]


@pytest.mark.parametrize("policy", SCOPED_ROWS, ids=_id)
def test_malformed_identifier_is_404(world: World, policy: RoutePolicy) -> None:
    assert _request(world, policy, "a", variant="malformed").status_code == 404


def test_body_validation_says_nothing_about_the_ids(world: World) -> None:
    """The body is validated before the handler runs, so a malformed body is answered the same way whether the
    project in the path is the caller's or another account's. That is why the ordering is safe."""
    create_scan = declared()[("POST", "/v1/projects/{project_id}/scans")]
    url, _ = call(world, create_scan)
    foreign = world.client("b").post(url, json={}, headers=world.headers("b"))
    own = world.client("a").post(url, json={}, headers=world.headers("a"))
    assert foreign.status_code == own.status_code == 422
    assert foreign.json()["message"] == own.json()["message"]


@pytest.mark.parametrize("policy", MUTATIONS, ids=_id)
def test_mutation_requires_origin_and_csrf(world: World, policy: RoutePolicy) -> None:
    assert _request(world, policy, "a", origin=None).status_code == 403
    assert _request(world, policy, "a", origin="https://evil.example").status_code == 403
    assert _request(world, policy, "a", csrf="missing").status_code == 403
    assert _request(world, policy, "a", csrf="bad").status_code == 403
    for r in (_request(world, policy, "a", origin=None), _request(world, policy, "a", csrf="bad")):
        assert r.json()["code"] == "forbidden"
    # With both present the request reaches the handler: the gate is not a blanket refusal.
    gate = _request(world, policy, "a", variant="gate")
    assert gate.status_code not in (401, 403)


@pytest.mark.parametrize("policy", PRE_SESSION_ROWS, ids=_id)
def test_pre_session_route_requires_origin(world: World, policy: RoutePolicy) -> None:
    assert _request(world, policy, origin=None).status_code == 403
    assert _request(world, policy, origin="https://evil.example").status_code == 403
    assert _request(world, policy).status_code != 403


def _repeated(response: Any) -> Any:
    """The answer a read repeats. A JSON body is compared as JSON; a document route (the report PDF) as bytes."""
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return response.content


@pytest.mark.parametrize("policy", READS, ids=_id)
def test_reads_are_stable_on_reload(world: World, policy: RoutePolicy) -> None:
    who = "a" if policy.access == ACCOUNT else None
    first = _request(world, policy, who)
    second = _request(world, policy, who)
    assert first.status_code == second.status_code
    assert _repeated(first) == _repeated(second)
    if who is None:
        return
    # A reload keeps the cookie and sends neither Origin nor a CSRF token; a read must not need them.
    url, kwargs = call(world, policy)
    reloaded = world.client(who).request(policy.method, url, **kwargs)
    assert reloaded.status_code == first.status_code
    assert _repeated(reloaded) == _repeated(first)


def test_listings_only_show_the_callers_own_rows(world: World) -> None:
    projects = declared()[("GET", "/v1/projects")]
    connections = declared()[("GET", "/v1/model-connections")]
    mine = _request(world, projects, "a").json()["items"]
    assert {p["id"] for p in mine} >= {world.ids["project"], world.ids["second_project"]}
    assert _request(world, projects, "b").json()["items"] == []
    assert [c["id"] for c in _request(world, connections, "a").json()["items"]] == [world.ids["connection"]]
    assert _request(world, connections, "b").json()["items"] == []


def test_denials_are_audited(world: World) -> None:
    def denied(event_type: str) -> int:
        with world.engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM audit_events WHERE outcome='denied' AND event_type=:e"),
                             {"e": event_type}).scalar_one()

    project_create = declared()[("POST", "/v1/projects")]
    before = denied("csrf.origin")
    assert _request(world, project_create, "a", origin=None).status_code == 403
    assert denied("csrf.origin") == before + 1

    before = denied("csrf.token")
    assert _request(world, project_create, "a", csrf="missing").status_code == 403
    assert denied("csrf.token") == before + 1

    read_project = declared()[("GET", "/v1/projects/{project_id}")]
    before = denied("project.access")
    assert _request(world, read_project, "b").status_code == 404
    with world.engine.connect() as c:
        actor = c.execute(text("SELECT actor_id FROM audit_events WHERE outcome='denied' AND event_type='project.access' "
                               "ORDER BY occurred_at DESC, id DESC LIMIT 1")).scalar_one()
    assert denied("project.access") == before + 1
    assert str(actor) == world.ids["account_b"]
