# REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
"""Upload routes: intents, content upload, artifact finalize with size, digest and archive checks."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from typing import Any

from fastapi import Depends, FastAPI, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import (
    CommitOnError,
    Conflict,
    NotFound,
    PayloadTooLarge,
    Unprocessable,
)
from tracex.core.ids import new_id, parse_id
from tracex.core.pagination import decode_cursor, page_size, paginate, ts_key
from tracex.infrastructure.storage.objects import ObjectStoreError
from tracex.modules.ingestion.spool import spool_body
from tracex.modules.ingestion.validators.archive import SIZE_LIMIT_CODES, ArchiveRejected, validate_zip
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class AssetIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._ /-]+$")


class FinalizeIn(BaseModel):
    intent_id: str


class AssetOut(BaseModel):
    id: str
    identifier: str
    kind: str


class AssetListOut(BaseModel):
    items: list[AssetOut]
    next_cursor: str | None


class ArtifactOut(BaseModel):
    artifact_id: str
    asset_id: str
    kind: str
    artifact_version_id: str
    digest: str
    size_bytes: int
    created_at: str


class ArtifactListOut(BaseModel):
    items: list[ArtifactOut]
    next_cursor: str | None


class UploadIntentOut(BaseModel):
    id: str
    upload_url: str


class FinalizedArtifactOut(BaseModel):
    artifact_id: str
    artifact_version_id: str
    reused: bool


class IntentIn(BaseModel):
    asset_id: str
    expected_size: int = Field(gt=0)
    expected_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


def asset_owned(conn: Connection, project_id: Any, asset_id: str) -> Any:
    aid = parse_id(asset_id)
    row = conn.execute(text("SELECT id, identifier FROM assets WHERE id=:a AND project_id=:p"),
                       {"a": aid, "p": project_id}).first() if aid else None
    if row is None:
        raise NotFound()
    return row


def intent_row(conn: Connection, project_id: Any, intent_id: str) -> Any:
    iid = parse_id(intent_id)
    row = conn.execute(text("SELECT * FROM upload_intents WHERE id=:i AND project_id=:p FOR UPDATE"),
                       {"i": iid, "p": project_id}).first() if iid else None
    if row is None:
        raise NotFound()
    return row


class RejectedArchive(Unprocessable, CommitOnError):
    """422 that must still commit the intent's new state."""


class RejectedArchiveTooLarge(PayloadTooLarge, CommitOnError):
    """413 for an archive over one of the size limits, which is the same condition the intent creation refuses."""


def register(app: FastAPI, d: Deps) -> None:
    limits, now, limiter, store, audit_denied, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.store, d.audit_denied, d.project_for, d.principal_dep, d.conn_dep
    secret = d.secret

    @app.post("/v1/projects/{project_id}/assets", status_code=201, response_model=AssetOut)
    def create_asset(project_id: str, body: AssetIn, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep)) -> AssetOut:
        proj = project_for(conn, p, project_id)
        row = conn.execute(
            text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source',:i) "
                 "ON CONFLICT (project_id,kind,identifier) DO NOTHING RETURNING id"),
            {"p": proj.id, "i": body.identifier},
        ).first()
        if row is None:
            raise Conflict("An asset with this identifier already exists.")
        return AssetOut(id=str(row.id), identifier=body.identifier, kind="source")

    @app.get("/v1/projects/{project_id}/assets", response_model=AssetListOut)
    def list_assets(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                    limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> AssetListOut:
        proj = project_for(conn, p, project_id)
        size = page_size(limits, limit)
        scope = f"assets:{proj.id}"
        after = decode_cursor(d.secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT id,kind,identifier,created_at FROM assets WHERE project_id=:p "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY created_at,id LIMIT :l"),
            {"p": proj.id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, d.secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
        return AssetListOut(items=[AssetOut(id=str(r.id), kind=r.kind, identifier=r.identifier) for r in page.rows],
                            next_cursor=page.next_cursor)

    @app.get("/v1/projects/{project_id}/artifacts", response_model=ArtifactListOut)
    def list_artifacts(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep),
                       limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> ArtifactListOut:
        proj = project_for(conn, p, project_id)
        size = page_size(limits, limit)
        scope = f"artifacts:{proj.id}"
        after = decode_cursor(d.secret, scope, cursor, 2) if cursor else None
        rows = conn.execute(
            text("SELECT a.id AS artifact_id, a.asset_id, a.kind, v.id AS version_id, v.digest, v.size_bytes, v.created_at "
                 "FROM artifacts a JOIN artifact_versions v ON v.project_id=a.project_id AND v.artifact_id=a.id "
                 "WHERE a.project_id=:p "
                 "AND (CAST(:ts AS timestamptz) IS NULL OR (v.created_at, v.id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
                 "ORDER BY v.created_at, v.id LIMIT :l"),
            {"p": proj.id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
        page = paginate(rows, size, d.secret, scope, lambda r: [ts_key(r.created_at), str(r.version_id)])
        return ArtifactListOut(
            items=[ArtifactOut(artifact_id=str(r.artifact_id), asset_id=str(r.asset_id), kind=r.kind,
                               artifact_version_id=str(r.version_id), digest=r.digest, size_bytes=r.size_bytes,
                               created_at=r.created_at.isoformat()) for r in page.rows],
            next_cursor=page.next_cursor)

    @app.post("/v1/projects/{project_id}/upload-intents", status_code=201, response_model=UploadIntentOut)
    def create_intent(project_id: str, body: IntentIn, idempotency_key: idempotency.IdempotencyKey,
                      p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        asset = asset_owned(conn, proj.id, body.asset_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="upload_intent.create",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"asset_id": str(asset.id), "expected_size": body.expected_size,
                                          "expected_digest": body.expected_digest})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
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
        view = UploadIntentOut(id=str(iid), upload_url=f"/v1/projects/{proj.id}/upload-intents/{iid}/content")
        done.record(status_code=201, body=view.model_dump())
        return view

    @app.put("/v1/projects/{project_id}/upload-intents/{intent_id}/content", status_code=204)
    async def put_content(project_id: str, intent_id: str, request: Request,
                          idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Response:
        proj = project_for(conn, p, project_id)
        intent = intent_row(conn, proj.id, intent_id)
        # The body is spooled as it arrives and hashed on the way, never held in one piece in memory. The cap is the
        # declared size bounded by the archive limit, enforced while reading, so one upload cannot make the server
        # buffer more than the spool threshold plus one chunk.
        cap = min(intent.expected_size, limits.zip_max_compressed_bytes)
        body = await spool_body(request.stream(), cap)
        try:
            # The bytes are the payload, so the digest is taken after reading them. A retry of a completed upload
            # replays the 204 before the intent-state check, which is why the state is checked after this point.
            done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="upload_content.put",
                                     key=idempotency_key, project_id=proj.id,
                                     payload={"intent_id": str(intent.id), "size": body.size, "sha256": body.digest})
            if (stored := done.stored()) is not None:
                return done.replay(stored)
            if intent.state != "pending" or intent.expires_at <= now():
                raise Conflict("Upload intent is not open.")
            if body.size != intent.expected_size or body.digest != intent.expected_digest:
                raise Unprocessable("Upload does not match the declared size and digest.")
            if "@" in intent.object_key or intent.reuse_object_key is not None:
                # A retried PUT for the same intent: the bytes are already stored (or already reused) and immutable,
                # so nothing is written twice. Finalize re-verifies them against the pinned digest.
                return Response(status_code=204)
            # Bytes this project already holds are reused instead of written again. The digest identifies the
            # content and the stored version is immutable, so one copy serves every artifact with those bytes
            # (ADR-028). The lookup is project-scoped: bytes never cross a project boundary.
            existing = conn.execute(
                text("SELECT object_key, object_version FROM artifact_versions "
                     "WHERE project_id=:p AND digest=:d ORDER BY created_at, id LIMIT 1"),
                {"p": proj.id, "d": intent.expected_digest},
            ).first()
            if existing is not None:
                conn.execute(
                    text("UPDATE upload_intents SET reuse_object_key=:k, reuse_object_version=:v, updated_at=:n WHERE id=:i"),
                    {"k": existing.object_key, "v": existing.object_version, "n": now(), "i": intent.id},
                )
                return Response(status_code=204)
            key = intent.object_key.split("@")[0]
            try:
                stored_object = store.put_stream(key, body.file)
            except ObjectStoreError as exc:
                raise Unprocessable("Object could not be stored.") from exc
            conn.execute(text("UPDATE upload_intents SET object_key=:k, updated_at=:n WHERE id=:i"),
                         {"k": f"{key}@{stored_object.version}", "n": now(), "i": intent.id})
            done.record(status_code=204)
            return Response(status_code=204)
        finally:
            body.file.close()

    @app.post("/v1/projects/{project_id}/artifacts/finalize", status_code=201, response_model=FinalizedArtifactOut)
    def finalize(project_id: str, body: FinalizeIn, idempotency_key: idempotency.IdempotencyKey,
                 p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep)) -> Any:
        proj = project_for(conn, p, project_id)
        # A project id that does not own the intent answers 404: an intent is never usable from another project.
        intent = intent_row(conn, proj.id, body.intent_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="artifact.finalize",
                                 key=idempotency_key, project_id=proj.id, payload={"intent_id": str(intent.id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        if intent.state != "pending" or intent.expires_at <= now():
            raise Conflict("Upload intent is not open.")  # a finalized intent can never be reused

        def reject(code: str) -> RejectedArchive | RejectedArchiveTooLarge:
            audit_denied("upload.reject", p.account_id, f"{intent.id}:{code}")
            # The intent is closed in the same transaction as the check, and the error asks the request
            # transaction to commit instead of roll back (CommitOnError), so a rejected archive cannot be
            # retried and nothing needs a second connection or a mid-transaction commit.
            conn.execute(text("UPDATE upload_intents SET state='rejected', updated_at=:n WHERE id=:i"),
                         {"n": now(), "i": intent.id})
            if code in SIZE_LIMIT_CODES:
                return RejectedArchiveTooLarge(f"Archive rejected: {code}")
            # A content problem is not a size limit: 422 with the code the status vocabulary already uses, so a client
            # can branch on the reason instead of parsing the message.
            return RejectedArchive(f"Archive rejected: {code}", code="archive_rejected")

        reused = intent.reuse_object_key is not None
        if reused:
            key, version = intent.reuse_object_key, intent.reuse_object_version
        elif "@" in intent.object_key:
            key, version = intent.object_key.split("@", 1)
        else:
            raise Conflict("No content was uploaded for this intent.")
        try:
            data = store.get(key, version)
        except ObjectStoreError as exc:
            raise reject("object_missing") from exc
        # Digest pinning: the bytes that get reviewed are the stored ones, and their digest is recomputed
        # here instead of trusted from the intent (REQ-003; Blueprint 06, upload version race).
        digest = hashlib.sha256(data).hexdigest()
        if len(data) != intent.expected_size or digest != intent.expected_digest:
            raise reject("digest_mismatch")
        try:
            validate_zip(data, limits)
        except ArchiveRejected as exc:
            raise reject(exc.code) from exc
        art = conn.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip',:l) RETURNING id"),
            {"p": proj.id, "a": intent.asset_id, "l": "upload"}).scalar_one()
        av = conn.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,provenance) "
                 "VALUES (:p,:a,:k,:v,:d,:s,CAST(:prov AS jsonb)) RETURNING id"),
            {"p": proj.id, "a": art, "k": key, "v": version, "d": digest, "s": len(data),
             "prov": json.dumps({"upload_intent_id": str(intent.id), "reused": reused})}).scalar_one()
        conn.execute(text("UPDATE upload_intents SET state='finalized', updated_at=:n WHERE id=:i"), {"n": now(), "i": intent.id})
        view = FinalizedArtifactOut(artifact_id=str(art), artifact_version_id=str(av), reused=reused)
        done.record(status_code=201, body=view.model_dump())
        return view
