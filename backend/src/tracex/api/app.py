"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text

from tracex.api import routes_extra
from tracex.core.errors import (
    ApiError,
    Conflict,
    Forbidden,
    Malformed,
    NotFound,
    PayloadTooLarge,
    QuotaExceeded,
    Unauthenticated,
    Unavailable,
    Unprocessable,
)
from tracex.core.ids import new_id, parse_id
from tracex.core.limits import Limits
from tracex.core.settings import Settings
from tracex.infrastructure.observability.logging import request_id_var
from tracex.infrastructure.secrets.store import LocalSecretStore, SecretStore
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore, ObjectStoreError
from tracex.modules.identity import sessions
from tracex.modules.identity.oidc import OidcClient, OidcConfig
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip
from tracex.security import audit
from tracex.security.authorization import Principal, require_project
from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter
from tracex.security.session_policy import COOKIE_NAME, CSRF_HEADER, csrf_for, csrf_ok, origin_ok

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _err(status: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "request_id": request_id_var.get(), "retryable": retryable},
    )


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class AssetIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._ /-]+$")

class IntentIn(BaseModel):
    expected_size: int = Field(gt=0)
    expected_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

class ScanIn(BaseModel):
    asset_id: str


def create_app(engine: Engine, settings: Settings, limits: Limits, clock: Callable[[], datetime] | None = None,
               limiter: RateLimiter | None = None, store: ObjectStore | None = None,
               secrets: SecretStore | None = None, oidc: OidcClient | None = None) -> FastAPI:
    now = clock or (lambda: datetime.now(UTC))
    limiter = limiter or RateLimiter(DEFAULT_RULES)
    secret = settings.require_session_secret()
    store = store or LocalObjectStore(settings.object_store_dir)
    secrets = secrets or LocalSecretStore(settings.secret_store_dir, secret)
    app = FastAPI(title="TraceX API", version="0.1.0", docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def envelope(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = uuid.uuid4().hex
        request_id_var.set(rid)
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limits.max_json_body_bytes and not request.url.path.endswith("/content"):
            return _err(413, "limit_exceeded", "Request body is too large.")
        try:
            response = await call_next(request)
        except ApiError as exc:  # raised inside dependencies/middleware-level code
            response = _err(exc.status_code, exc.code, exc.message, exc.retryable)
        except Exception:  # noqa: BLE001
            log.error("unhandled error", exc_info=True)
            response = _err(500, "internal_error", "Something went wrong.")
        response.headers["X-Request-Id"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _err(exc.status_code, exc.code, exc.message, exc.retryable)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        if any(e.get("type") == "json_invalid" for e in exc.errors()):
            return _err(400, Malformed.code, "Malformed JSON body.")
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return _err(422, Unprocessable.code, "Invalid fields: " + ", ".join(fields))

    def audit_denied(event_type: str, actor_id: uuid.UUID | None, target: str | None = None) -> None:
        """Denials are written in their own transaction: the request transaction rolls back on the error."""
        with engine.begin() as c2:
            audit.record(c2, event_type=event_type, outcome="denied", actor_id=actor_id, target_id=target)

    def project_for(conn: Connection, p: Principal, project_id: str) -> Any:
        try:
            return require_project(conn, p, project_id, audit_denial=False)
        except NotFound:
            audit_denied("project.access", p.account_id, project_id[:64])
            raise

    def conn_dep() -> Any:
        with engine.begin() as c:
            yield c

    def principal_dep(request: Request, conn: Connection = Depends(conn_dep)) -> Principal:
        p = sessions.resolve(conn, request.cookies.get(COOKIE_NAME), now())
        if p is None:
            raise Unauthenticated("Sign in required.")
        if request.method not in SAFE_METHODS:
            if not origin_ok(request.headers.get("origin"), settings.allowed_origins):
                audit_denied("csrf.origin", p.account_id)
                raise Forbidden("Origin not allowed.")
            if not csrf_ok(secret, p.token_hash, request.headers.get(CSRF_HEADER)):
                audit_denied("csrf.token", p.account_id)
                raise Forbidden("CSRF token missing or invalid.")
            limiter.check("mutation", str(p.account_id))
        return p

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if oidc is None and settings.oidc_issuer:
        oidc = OidcClient(OidcConfig(settings.oidc_issuer, settings.oidc_audience, settings.oidc_client_secret.get_secret_value(),
                                     settings.oidc_redirect_uri), secret)
    login_cookie = "tx_login"

    def _cookie(resp: Response, name: str, value: str, max_age: int, path: str = "/") -> None:
        resp.set_cookie(name, value, max_age=max_age, path=path, httponly=True, secure=settings.cookie_secure, samesite="lax")

    @app.get("/api/auth/login", status_code=302)
    def login(request: Request) -> Response:
        if oidc is None:
            raise Unavailable("Sign-in is not configured.")
        limiter.check("login", request.client.host if request.client else "unknown")
        url, sealed = oidc.begin()
        resp = RedirectResponse(url, status_code=302)
        _cookie(resp, login_cookie, sealed, 600, "/api/auth")
        return resp

    @app.get("/api/auth/callback", status_code=302)
    def callback(request: Request, code: str = "", state: str = "") -> Response:
        if oidc is None:
            raise Unavailable("Sign-in is not configured.")
        limiter.check("login", request.client.host if request.client else "unknown")
        try:
            ident = oidc.complete(code, state, request.cookies.get(login_cookie))
        except Unauthenticated:
            audit_denied("auth.login", None)
            raise
        with engine.begin() as c:
            acc = c.execute(
                text("INSERT INTO accounts(issuer,subject,display_name) VALUES (:i,:s,:d) "
                     "ON CONFLICT (issuer,subject) DO UPDATE SET display_name=EXCLUDED.display_name RETURNING id,status"),
                {"i": ident.issuer, "s": ident.subject, "d": ident.display_name}).one()
            if acc.status != "active":
                raise Forbidden("Account is disabled.")
            old = sessions.resolve(c, request.cookies.get(COOKIE_NAME), now())
            if old is not None:  # rotation: an earlier session never survives a new login
                sessions.revoke(c, old.token_hash, now())
            token = sessions.create_session(c, acc.id, now(), settings.session_ttl_seconds)
            audit.record(c, event_type="auth.login", outcome="allowed", actor_id=acc.id)
        resp = RedirectResponse("/", status_code=302)
        _cookie(resp, COOKIE_NAME, token, settings.session_ttl_seconds)
        resp.delete_cookie(login_cookie, path="/api/auth")
        return resp

    @app.get("/api/session")
    def get_session(p: Principal = Depends(principal_dep)) -> dict[str, Any]:
        return {"account_id": str(p.account_id), "csrf_token": csrf_for(secret, p.token_hash)}

    @app.post("/api/session/logout", status_code=204)
    def logout(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> JSONResponse:
        sessions.revoke(conn, p.token_hash, now())
        r = JSONResponse(status_code=204, content=None)
        r.delete_cookie(COOKIE_NAME)
        return r

    def _project(row: Any) -> dict[str, Any]:
        return {"id": str(row.id), "name": row.name, "state": row.state, "created_at": row.created_at.isoformat()}

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        row = conn.execute(
            text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id,name,state,created_at"),
            {"a": p.account_id, "n": body.name.strip()},
        ).one()
        audit.record(conn, event_type="project.create", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        return _project(row)

    @app.get("/api/projects")
    def list_projects(p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep), limit: int = 0,
                      offset: int = 0) -> dict[str, Any]:
        size = min(limit or limits.page_size_default, limits.page_size_max)
        rows = conn.execute(
            text("SELECT id,name,state,created_at FROM projects WHERE account_id=:a AND state='active' "
                 "ORDER BY created_at, id LIMIT :l OFFSET :o"),
            {"a": p.account_id, "l": size, "o": max(offset, 0)},
        ).all()
        return {"items": [_project(r) for r in rows], "limit": size, "offset": max(offset, 0)}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        return _project(project_for(conn, p, project_id))

    @app.delete("/api/projects/{project_id}", status_code=202)
    def delete_project(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, str]:
        row = project_for(conn, p, project_id)
        # Becomes inaccessible immediately; the purge job is deferred (docs/foundation/known-gaps.md).
        conn.execute(text("UPDATE projects SET state='deleting', updated_at=:n WHERE id=:i"), {"n": now(), "i": row.id})
        audit.record(conn, event_type="project.delete", outcome="allowed", actor_id=p.account_id, project_id=row.id)
        return {"state": "deleting"}

    def _asset_owned(conn: Connection, project_id: Any, asset_id: str) -> Any:
        aid = parse_id(asset_id)
        row = conn.execute(text("SELECT id, identifier FROM assets WHERE id=:a AND project_id=:p"),
                           {"a": aid, "p": project_id}).first() if aid else None
        if row is None:
            raise NotFound()
        return row

    @app.post("/api/projects/{project_id}/assets", status_code=201)
    def create_asset(project_id: str, body: AssetIn, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        row = conn.execute(
            text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source',:i) "
                 "ON CONFLICT (project_id,kind,identifier) DO NOTHING RETURNING id"),
            {"p": proj.id, "i": body.identifier},
        ).first()
        if row is None:
            raise Conflict("An asset with this identifier already exists.")
        return {"id": str(row.id), "identifier": body.identifier, "kind": "source"}

    @app.post("/api/projects/{project_id}/assets/{asset_id}/upload-intents", status_code=201)
    def create_intent(project_id: str, asset_id: str, body: IntentIn, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        asset = _asset_owned(conn, proj.id, asset_id)
        limiter.check("upload", str(p.account_id))
        if body.expected_size > limits.zip_max_compressed_bytes:
            raise PayloadTooLarge("Archive exceeds the upload size limit.")
        iid = new_id()
        conn.execute(
            text("INSERT INTO upload_intents(id,project_id,asset_id,created_by,artifact_kind,object_key,expected_digest,expected_size,expires_at) "
                 "VALUES (:i,:p,:a,:c,'zip',:k,:d,:s,:e)"),
            {"i": iid, "p": proj.id, "a": asset.id, "c": p.account_id, "k": f"projects/{proj.id}/uploads/{iid}.zip",
             "d": body.expected_digest, "s": body.expected_size,
             "e": now() + timedelta(seconds=limits.temp_upload_ttl_seconds)},
        )
        return {"id": str(iid), "upload_url": f"/api/projects/{proj.id}/upload-intents/{iid}/content"}

    def _intent(conn: Connection, project_id: Any, intent_id: str) -> Any:
        iid = parse_id(intent_id)
        row = conn.execute(text("SELECT * FROM upload_intents WHERE id=:i AND project_id=:p FOR UPDATE"),
                           {"i": iid, "p": project_id}).first() if iid else None
        if row is None:
            raise NotFound()
        return row

    @app.put("/api/projects/{project_id}/upload-intents/{intent_id}/content", status_code=204)
    async def put_content(project_id: str, intent_id: str, request: Request, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep)) -> Response:
        proj = project_for(conn, p, project_id)
        intent = _intent(conn, proj.id, intent_id)
        if intent.state != "pending" or intent.expires_at <= now():
            raise Conflict("Upload intent is not open.")
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > intent.expected_size:
                raise PayloadTooLarge("Upload is larger than declared.")
        if len(data) != intent.expected_size or hashlib.sha256(data).hexdigest() != intent.expected_digest:
            raise Unprocessable("Upload does not match the declared size and digest.")
        key = intent.object_key.split("@")[0]
        try:
            stored = store.put(key, data)
        except ObjectStoreError as exc:
            raise Unprocessable("Object could not be stored.") from exc
        conn.execute(text("UPDATE upload_intents SET object_key=:k, updated_at=:n WHERE id=:i"),
                     {"k": f"{key}@{stored.version}", "n": now(), "i": intent.id})
        return Response(status_code=204)

    @app.post("/api/projects/{project_id}/upload-intents/{intent_id}/finalize", status_code=201)
    def finalize(project_id: str, intent_id: str, p: Principal = Depends(principal_dep),
                 conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        intent = _intent(conn, proj.id, intent_id)
        if intent.state != "pending" or intent.expires_at <= now():
            raise Conflict("Upload intent is not open.")  # a finalized intent can never be reused
        if "@" not in intent.object_key:
            raise Conflict("No content was uploaded for this intent.")
        key, version = intent.object_key.split("@", 1)
        data = store.get(key, version)
        try:
            validate_zip(data, limits)
        except ArchiveRejected as exc:
            audit_denied("upload.reject", p.account_id, str(intent.id))
            conn.execute(text("UPDATE upload_intents SET state='rejected', updated_at=:n WHERE id=:i"), {"n": now(), "i": intent.id})
            conn.commit()
            raise Unprocessable(f"Archive rejected: {exc.code}") from exc
        art = conn.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip',:l) RETURNING id"),
            {"p": proj.id, "a": intent.asset_id, "l": "upload"}).scalar_one()
        av = conn.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:k,:v,:d,:s) RETURNING id"),
            {"p": proj.id, "a": art, "k": key, "v": version, "d": intent.expected_digest, "s": intent.expected_size}).scalar_one()
        conn.execute(text("UPDATE upload_intents SET state='finalized', updated_at=:n WHERE id=:i"), {"n": now(), "i": intent.id})
        return {"artifact_id": str(art), "artifact_version_id": str(av)}

    def _scan_view(conn: Connection, project_id: Any, scan_id: str) -> Any:
        sid = parse_id(scan_id)
        row = conn.execute(
            text("SELECT r.id AS review_id, rr.id AS run_id, rr.state, rr.ended_at FROM reviews r JOIN review_runs rr "
                 "ON rr.review_id=r.id AND rr.project_id=r.project_id WHERE r.id=:s AND r.project_id=:p "
                 "ORDER BY rr.attempt DESC LIMIT 1"), {"s": sid, "p": project_id}).first() if sid else None
        if row is None:
            raise NotFound()
        return row

    @app.post("/api/projects/{project_id}/scans")
    def create_scan(project_id: str, body: ScanIn, response: Response, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep),
                    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        if not idempotency_key or not (8 <= len(idempotency_key) <= 128):
            raise Unprocessable("Idempotency-Key header (8 to 128 characters) is required.")
        asset = _asset_owned(conn, proj.id, body.asset_id)
        digest = hashlib.sha256(json.dumps({"asset": str(asset.id)}, sort_keys=True).encode()).hexdigest()
        existing = conn.execute(
            text("SELECT id, request_digest FROM reviews WHERE project_id=:p AND requested_by=:a AND idempotency_key=:k"),
            {"p": proj.id, "a": p.account_id, "k": idempotency_key}).first()
        if existing is not None:
            if existing.request_digest != digest:
                raise Conflict("Idempotency-Key was already used with a different request.")
            response.status_code = 200
            return {"scan_id": str(existing.id), "replayed": True}
        limiter.check("scan", str(p.account_id))
        active = conn.execute(
            text("SELECT count(*) FROM review_runs rr JOIN reviews r ON r.id=rr.review_id AND r.project_id=rr.project_id "
                 "JOIN projects pr ON pr.id=r.project_id WHERE pr.account_id=:a AND rr.state NOT IN "
                 "('completed','partial','failed','cancelled')"), {"a": p.account_id}).scalar_one()
        if active >= limits.active_reviews_per_account:
            raise QuotaExceeded("Too many active scans.")
        has_artifact = conn.execute(
            text("SELECT 1 FROM artifacts a JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
                 "WHERE a.asset_id=:a AND a.project_id=:p LIMIT 1"), {"a": asset.id, "p": proj.id}).first()
        if has_artifact is None:
            raise Unprocessable("The asset has no uploaded artifact.")
        rid = conn.execute(
            text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) VALUES (:p,:d,:k,:a) "
                 "ON CONFLICT (project_id,requested_by,idempotency_key) DO NOTHING RETURNING id"),
            {"p": proj.id, "d": digest, "k": idempotency_key, "a": p.account_id}).scalar()
        if rid is None:  # lost a race with an identical concurrent request
            raise Conflict("A request with this Idempotency-Key is in progress.")
        run = conn.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                           {"p": proj.id, "r": rid}).scalar_one()
        conn.execute(
            text("INSERT INTO run_manifests(project_id,run_id,schema_version,classifier_version,versions,budgets,config_digest) "
                 "VALUES (:p,:r,1,'foundation-0',CAST(:v AS jsonb),CAST(:b AS jsonb),:d)"),
            {"p": proj.id, "r": run, "v": json.dumps({"limits": limits.version}), "b": json.dumps(limits.model_dump(by_alias=True)),
             "d": hashlib.sha256(limits.model_dump_json().encode()).hexdigest()})
        conn.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a)"),
                     {"p": proj.id, "r": run, "a": asset.id})
        conn.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                     {"p": proj.id, "r": run, "k": f"run:{run}"})
        audit.record(conn, event_type="scan.create", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(rid))
        response.status_code = 202
        return {"scan_id": str(rid), "replayed": False}

    @app.get("/api/projects/{project_id}/scans/{scan_id}")
    def get_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = _scan_view(conn, proj.id, scan_id)
        return {"scan_id": str(v.review_id), "state": v.state, "ended_at": v.ended_at.isoformat() if v.ended_at else None}

    @app.post("/api/projects/{project_id}/scans/{scan_id}/cancel", status_code=202)
    def cancel_scan(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> dict[str, str]:
        proj = project_for(conn, p, project_id)
        v = _scan_view(conn, proj.id, scan_id)
        locked = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": v.run_id}).scalar_one()
        if locked in ("completed", "partial", "failed", "cancelled"):
            raise Conflict("The scan already finished.")
        conn.execute(text("UPDATE review_runs SET state='cancelled', ended_at=:n, updated_at=:n WHERE id=:r"), {"n": now(), "r": v.run_id})
        audit.record(conn, event_type="scan.cancel", outcome="allowed", actor_id=p.account_id, project_id=proj.id, target_id=str(v.review_id))
        return {"state": "cancelled"}

    @app.get("/api/projects/{project_id}/scans/{scan_id}/report")
    def get_report(project_id: str, scan_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        v = _scan_view(conn, proj.id, scan_id)
        ref = conn.execute(text("SELECT payload_ref FROM reports WHERE run_id=:r AND project_id=:p"), {"r": v.run_id, "p": proj.id}).scalar()
        if ref is None:
            raise Conflict("The report is not ready.")
        return json.loads(ref[len("inline:"):])

    routes_extra.register(app, principal_dep=principal_dep, conn_dep=conn_dep, project_for=project_for,
                          scan_view=_scan_view, secrets=secrets)
    _ = NotFound, PayloadTooLarge
    return app
