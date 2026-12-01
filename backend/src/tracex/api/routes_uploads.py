"""FastAPI application factory. Every dependency is passed in, so tests build isolated apps."""

from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from tracex.api.deps import Deps
from tracex.core.errors import (
    Conflict,
    NotFound,
    PayloadTooLarge,
    Unprocessable,
)
from tracex.core.ids import new_id, parse_id
from tracex.infrastructure.storage.objects import ObjectStoreError
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class AssetIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._ /-]+$")


class IntentIn(BaseModel):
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


def register(app: FastAPI, d: Deps) -> None:
    limits, now, limiter, store, audit_denied, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.store, d.audit_denied, d.project_for, d.principal_dep, d.conn_dep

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
        asset = asset_owned(conn, proj.id, asset_id)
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

    @app.put("/api/projects/{project_id}/upload-intents/{intent_id}/content", status_code=204)
    async def put_content(project_id: str, intent_id: str, request: Request, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep)) -> Response:
        proj = project_for(conn, p, project_id)
        intent = intent_row(conn, proj.id, intent_id)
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
        intent = intent_row(conn, proj.id, intent_id)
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
