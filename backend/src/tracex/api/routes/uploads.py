"""Upload routes: intents, content upload, artifact finalize with size, digest and archive checks.

The domain is in ``modules/ingestion/service.py`` (the upload) and ``modules/assets/service.py`` (what an upload is
attached to).
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Request, Response
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.pagination import page_size
from tracex.modules.assets import service as assets
from tracex.modules.ingestion import service as ingestion
from tracex.modules.ingestion.spool import spool_body
from tracex.security.authorization import Principal

log = logging.getLogger("tracex.api")


#: What an identifier may be for the kinds that are a name: a repository, a contract, a policy.
NAME_IDENTIFIER = re.compile(r"[A-Za-z0-9._ /-]+")

#: What a ``url`` asset's identifier is: an http or https address and nothing else. No other scheme - a `file:` or a
#: `javascript:` value is not an address this product reads, and `data:` would be a payload wearing a URL.
URL_IDENTIFIER = re.compile(r"https?://[^\s]+")


class AssetIn(BaseModel):
    """The body that registers an asset.

    The identifier is checked per kind, not once for all of them: a `url` asset is an http or https address, and every
    other kind is a name. The pattern the contract publishes is the union of the two shapes, because one JSON Schema
    pattern cannot say "this shape for that kind"; the kind rule itself is enforced here and stated in the field's
    description, and a value that breaks it is a 422 naming the field, exactly as a broken pattern was before.

    The URL is kept as data. Nothing normalises it - not a trailing slash, not the case of the host - so the same
    string twice is the same asset and a conflict, while two strings that differ are two assets.
    """

    #: ``kind`` is declared before ``identifier`` so the field validator below can read it: pydantic validates in
    #: declaration order, and a rule that depends on another field has to come after it.
    kind: Literal["source", "url", "openapi", "policy"] = Field(
        default="source", description="What this asset is. A repository tree is `source`, the only kind the pipeline "
                                      "reads as code; `url` is an address kept as data; `openapi` is what a contract "
                                      "is stored against; `policy` is what a policy document is stored against.")
    identifier: str = Field(
        min_length=1, max_length=200, pattern=r"^(?:[A-Za-z0-9._ /-]+|https?://[^\s]+)$",
        description="A name for a `source`, `openapi` or `policy` asset; an http or https URL for a `url` asset. "
                    "Stored exactly as given: no normalisation is applied.")

    @field_validator("identifier")
    @classmethod
    def _identifier_matches_its_kind(cls, value: str, info: ValidationInfo) -> str:
        """The rule one JSON Schema pattern cannot state: which shape this kind's identifier has to be."""
        kind = info.data.get("kind", "source")
        shape = URL_IDENTIFIER if kind == "url" else NAME_IDENTIFIER
        if shape.fullmatch(value) is None:
            wanted = "an http or https URL" if kind == "url" else "letters, digits, spaces and . _ / -"
            raise ValueError(f"must be {wanted} for a {kind} asset")
        return value


class FinalizeIn(BaseModel):
    intent_id: str


class AssetOut(BaseModel):
    id: str
    identifier: str
    kind: str
    exposure: str
    criticality: str


class AssetDeclarationIn(BaseModel):
    """The owner's declaration of how the asset is reached and how important it is (ADR-036). Omitted fields keep their value."""

    exposure: str | None = Field(default=None, pattern=r"^(unknown|internal|internet)$")
    criticality: str | None = Field(default=None, pattern=r"^(unknown|low|medium|high|critical)$")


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


def register(app: FastAPI, d: Deps) -> None:
    limits, now, limiter, store, audit_denied, project_for, principal_dep, conn_dep = d.limits, d.now, d.limiter, d.store, d.audit_denied, d.project_for, d.principal_dep, d.conn_dep
    settings = d.settings
    engine, verify_principal_dep = d.engine, d.verify_principal_dep
    secret = d.secret

    @app.post("/v1/projects/{project_id}/assets", status_code=201, response_model=AssetOut)
    def create_asset(project_id: str, body: AssetIn, p: Principal = Depends(principal_dep),
                     conn: Connection = Depends(conn_dep, scope="function")) -> AssetOut:
        proj = project_for(conn, p, project_id)
        asset = assets.create(conn, project_id=proj.id, identifier=body.identifier, kind=body.kind)
        return AssetOut(id=str(asset.asset_id), identifier=asset.identifier, kind=asset.kind,
                        exposure=asset.exposure, criticality=asset.criticality)

    @app.patch("/v1/projects/{project_id}/assets/{asset_id}", response_model=AssetOut)
    def declare_asset(project_id: str, asset_id: str, body: AssetDeclarationIn,
                      idempotency_key: idempotency.IdempotencyKey, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """The owner declares the asset's exposure and business criticality, which is what the risk policy reads (ADR-036).

        Nothing in a repository proves internet reachability, so this declaration is the only input the escalation rule
        has. It applies to the assessments of later scans; a stored assessment keeps the declaration it read.
        """
        proj = project_for(conn, p, project_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="asset.declare", key=idempotency_key,
                                 project_id=proj.id,
                                 payload={"asset_id": asset_id, "exposure": body.exposure,
                                          "criticality": body.criticality})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        asset = assets.declare(conn, project_id=proj.id, asset_id=asset_id, exposure=body.exposure,
                               criticality=body.criticality, actor_id=p.account_id)
        view = AssetOut(id=str(asset.asset_id), identifier=asset.identifier, kind=asset.kind,
                        exposure=asset.exposure, criticality=asset.criticality).model_dump()
        done.record(status_code=200, body=view)
        return view

    @app.get("/v1/projects/{project_id}/assets", response_model=AssetListOut)
    def list_assets(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function"),
                    limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> AssetListOut:
        proj = project_for(conn, p, project_id)
        rows, next_cursor = assets.page(conn, project_id=proj.id, size=page_size(limits, limit), cursor=cursor,
                                        secret=d.secret)
        return AssetListOut(items=[AssetOut(id=str(r.asset_id), kind=r.kind, identifier=r.identifier,
                                            exposure=r.exposure, criticality=r.criticality) for r in rows],
                            next_cursor=next_cursor)

    @app.get("/v1/projects/{project_id}/artifacts", response_model=ArtifactListOut)
    def list_artifacts(project_id: str, p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function"),
                       limit: int | None = Query(default=None, ge=1), cursor: str | None = None,
                       order: Literal["oldest", "newest"] = Query(
                           default="oldest",
                           description="Which end of the list to start from. `oldest` is the default and the order "
                                       "this route has always had; `newest` is the same rows from the other end, "
                                       "ordered by creation time and then version id, with its own cursor."),
                       ) -> ArtifactListOut:
        """One page of a project's artifact versions.

        ``order=newest`` with ``limit=1`` is the bounded read for "the latest artifact": the client no longer has to
        walk every page of an oldest-first list to reach it (IMP-48). The response shape is the same in both orders.
        """
        proj = project_for(conn, p, project_id)
        rows, next_cursor = ingestion.page_artifacts(conn, project_id=proj.id, size=page_size(limits, limit),
                                                     cursor=cursor, secret=d.secret,
                                                     newest_first=order == "newest")
        return ArtifactListOut(
            items=[ArtifactOut(artifact_id=str(r.artifact_id), asset_id=str(r.asset_id), kind=r.kind,
                               artifact_version_id=str(r.version_id), digest=r.digest, size_bytes=r.size_bytes,
                               created_at=r.created_at.isoformat()) for r in rows],
            next_cursor=next_cursor)

    @app.post("/v1/projects/{project_id}/upload-intents", status_code=201, response_model=UploadIntentOut)
    def create_intent(project_id: str, body: IntentIn, idempotency_key: idempotency.IdempotencyKey,
                      p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        asset = assets.owned(conn, project_id=proj.id, asset_id=body.asset_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="upload_intent.create",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"asset_id": str(asset.asset_id), "expected_size": body.expected_size,
                                          "expected_digest": body.expected_digest})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        limiter.check("upload", str(p.account_id))
        intent = ingestion.create(conn, project_id=proj.id, asset_id=asset.asset_id, created_by=p.account_id,
                                  expected_size=body.expected_size, expected_digest=body.expected_digest,
                                  now=now(), limits=limits)
        view = UploadIntentOut(
            id=str(intent.intent_id),
            upload_url=f"/v1/projects/{proj.id}/upload-intents/{intent.intent_id}/content")
        done.record(status_code=201, body=view.model_dump())
        return view

    @app.put("/v1/projects/{project_id}/upload-intents/{intent_id}/content", status_code=204)
    async def put_content(project_id: str, intent_id: str, request: Request,
                          idempotency_key: idempotency.IdempotencyKey,
                          p: Principal = Depends(verify_principal_dep)) -> Response:
        """Accept the bytes one intent declared.

        Nothing is held open while the body arrives. The authorization check and the intent read are one short
        transaction that commits before the first chunk is read, and the write is a second transaction that opens
        after the last one. The route used to run both on the request's own transaction, so the connection sat idle
        inside a transaction for as long as the client took to send the archive, and Postgres ends a session that
        idles past ``idle_in_transaction_timeout_ms`` (30 s by default): an upload slower than that lost its
        connection after the body had been read, and the upload was lost with nothing recording why (ERR-24).

        Every database call opens its own connection inside the thread that runs it, so no ``Connection`` is used
        from two threads and the handler is async for the body alone (IMP-11, UNC-01). The intent is re-read under
        its row lock in the writing transaction, because two uploads of one intent can now overlap while their
        bodies are in flight.
        """

        def prepare() -> tuple[Any, ingestion.UploadIntent]:
            with engine.begin() as c:
                proj = project_for(c, p, project_id)
                return proj.id, ingestion.find_intent(c, project_id=proj.id, intent_id=intent_id)

        project, intent = await asyncio.to_thread(prepare)

        def answer_the_replay_without_the_body() -> Response | None:
            """Answer a retry of an upload that already landed before the bytes are read again (IMP-44).

            A retry of a completed 50 MiB upload used to transfer and hash all 50 MiB to receive the 204 it already
            had. Once the intent has been finalized or closed it carries the bytes it will ever have, so the request
            its key was recorded with can only have been the one that stored them: the payload that record was made
            with is the intent's own declared size and digest, and looking it up needs no body. A pending intent
            keeps the ordinary path, because there the body is still what decides between a replay and a 409 for the
            same key with different bytes.
            """
            if intent.state == "pending" or not ingestion.has_stored_bytes(intent):
                return None
            with engine.begin() as c:
                done = idempotency.begin(c, secret=secret, account_id=p.account_id, action="upload_content.put",
                                         key=idempotency_key, project_id=project,
                                         payload={"intent_id": str(intent.intent_id), "size": intent.expected_size,
                                                  "sha256": intent.expected_digest})
                stored = done.stored()
                return done.replay(stored) if stored is not None else None

        if (answered := await asyncio.to_thread(answer_the_replay_without_the_body)) is not None:
            return answered
        # The body is spooled as it arrives and hashed on the way, never held in one piece in memory. The cap is the
        # declared size bounded by the archive limit, enforced while reading, so one upload cannot make the server
        # buffer more than the spool threshold plus one chunk.
        cap = min(intent.expected_size, limits.zip_max_compressed_bytes)
        body = await spool_body(request.stream(), cap)
        try:
            # The bytes are the payload, so the digest is taken after reading them. A retry of a completed upload
            # replays the 204 before the intent-state check, which is why the state is checked after this point.
            def store_it() -> Response:
                with engine.begin() as c:
                    done = idempotency.begin(c, secret=secret, account_id=p.account_id, action="upload_content.put",
                                             key=idempotency_key, project_id=project,
                                             payload={"intent_id": str(intent.intent_id), "size": body.size,
                                                      "sha256": body.digest})
                    if (stored := done.stored()) is not None:
                        return done.replay(stored)
                    current = ingestion.find_intent(c, project_id=project, intent_id=str(intent.intent_id))
                    if ingestion.store_content(c, intent=current, body=body, store=store, now=now(),
                                               split_writes=settings.upload_version_column):
                        done.record(status_code=204)
                    return Response(status_code=204)

            return await asyncio.to_thread(store_it)
        finally:
            body.file.close()

    @app.post("/v1/projects/{project_id}/artifacts/finalize", status_code=201, response_model=FinalizedArtifactOut)
    def finalize(project_id: str, body: FinalizeIn, idempotency_key: idempotency.IdempotencyKey,
                 p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        proj = project_for(conn, p, project_id)
        # A project id that does not own the intent answers 404: an intent is never usable from another project.
        intent = ingestion.find_intent(conn, project_id=proj.id, intent_id=body.intent_id)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="artifact.finalize",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"intent_id": str(intent.intent_id)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        result = ingestion.finalize(conn, intent=intent, store=store, limits=limits, now=now(),
                                    deny=audit_denied, account_id=p.account_id)
        view = FinalizedArtifactOut(artifact_id=str(result.artifact_id),
                                    artifact_version_id=str(result.artifact_version_id), reused=result.reused)
        done.record(status_code=201, body=view.model_dump())
        return view
