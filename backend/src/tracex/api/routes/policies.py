"""The policy route: an internal policy document arrives as a stream and leaves as an artifact version.

The document is the body, not a field of one, and it is stored as the bytes that arrived. Nothing parses it: a policy is
data the review may later read, never something this route interprets, executes or resolves. The bytes are spooled and
refused the moment they pass ``openapi_or_policy_bytes``, and the digest in the answer is taken over exactly them, so a
reader that hashes what it read compares against the same value.

The asset is in the path because a policy is stored against one, and because that keeps the ownership check the one
every other project route makes: ``project_for`` resolves the project, then the asset is read inside it, and a foreign
project and a nonexistent one answer the same 404.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import PayloadTooLarge
from tracex.core.pagination import page_size
from tracex.modules.assets import service as assets
from tracex.modules.ingestion import service as ingestion
from tracex.modules.ingestion.spool import spool_body
from tracex.modules.intake import documents
from tracex.modules.intake import policies as policy_service
from tracex.security.authorization import Principal


class PolicyOut(BaseModel):
    """What a stored policy is, as a caller sees it. The bytes are not in the answer; the digest identifies them."""

    id: str = Field(description="The artifact version that holds the document.")
    artifact_id: str
    label: str
    digest: str = Field(description="SHA-256 of the accepted bytes, hex. A reader that hashes the stored bytes gets "
                                    "this value.")
    size_bytes: int
    created_at: str | None = None


class PolicyListItem(BaseModel):
    """One row of the policy list: the version's identity, its label and when it was stored.

    Chosen from what the screen shows rather than by taking the create answer apart. The screen lists versions by label
    and date and needs an id to key a row by, so those are the fields; the digest and the size are the create answer's
    for the request that stored those bytes, and no screen in the authorised interface consumes them from a list.
    """

    id: str = Field(description="The artifact version that holds the document.")
    label: str
    created_at: str | None = None


class PolicyListOut(BaseModel):
    """One page of the policy versions stored against an asset."""

    items: list[PolicyListItem]
    next_cursor: str | None = Field(default=None, description="Absent on the last page.")


def register(app: FastAPI, d: Deps) -> None:
    limits, store, project_for, verify_principal_dep = d.limits, d.store, d.project_for, d.verify_principal_dep
    engine, secret = d.engine, d.secret

    @app.post("/v1/projects/{project_id}/assets/{asset_id}/policies", status_code=201, response_model=PolicyOut,
              responses={
                  404: {"description": "The project or the asset is not the caller's: the same answer an id that never "
                                       "existed gets, so nothing is enumerated."},
                  409: {"description": "The same `Idempotency-Key` with a different request."},
              },
              # The body is the document, and the contract says so: an operation that declares no body cannot say what
              # it accepts or that it refuses one over the cap, and this route does both. `application/octet-stream`
              # rather than `application/json` because nothing here parses the document: a policy is stored as data and
              # read as data, so declaring a format the server never looks at would be a claim it cannot keep.
              openapi_extra={"requestBody": {
                  "required": True,
                  "content": {"application/octet-stream": {
                      "schema": {"type": "string", "format": "binary",
                                 "description": "The policy document itself, sent as bytes and stored as the bytes that "
                                                "arrived. Nothing is parsed, re-encoded or normalised, and the digest "
                                                "in the answer is taken over exactly these bytes."},
                  }},
                  "description": "The document itself, not a field of an envelope. Streamed and refused with 413 "
                                 "above `openapi_or_policy_bytes`.",
              }})
    async def store_policy(project_id: str, asset_id: str, request: Request,
                           idempotency_key: idempotency.IdempotencyKey,
                           label: str = Query(min_length=1, max_length=200,
                                              description="What this policy version is called."),
                           p: Principal = Depends(verify_principal_dep)) -> Any:
        """Store the document in the body as an artifact version of kind ``policy``.

        The authorization and the asset read are one short transaction that commits before the first chunk arrives, so
        no connection sits idle inside a transaction for as long as the client takes to send. The write is a second
        transaction, opened after the last chunk.

        The idempotency fingerprint covers the asset, the digest of the bytes, their size and ``label``. Repeating the
        identical request with the same ``Idempotency-Key`` replays the first answer, marked with
        ``Idempotency-Replayed: true``; the same key with any of those four changed, ``label`` included, is a 409
        conflict and writes nothing.
        """

        def prepare() -> Any:
            with engine.begin() as c:
                proj = project_for(c, p, project_id)
                return proj.id, assets.owned(c, project_id=proj.id, asset_id=asset_id)

        project, asset = await asyncio.to_thread(prepare)

        cap = limits.openapi_or_policy_bytes
        try:
            spooled = await spool_body(request.stream(), cap)
        except PayloadTooLarge as exc:
            # The spooler's own sentence is written for an upload intent that declared a size; this route declares
            # none, so the refusal is restated with the limit that refused it. The status and the code are the
            # spooler's, unchanged.
            raise PayloadTooLarge(
                f"A document is at most {cap} bytes ({documents.LIMIT_NAME}); the one sent is larger.") from exc
        try:
            body = spooled.file.read()
        finally:
            spooled.file.close()

        accepted = await asyncio.to_thread(policy_service.accept, body, max_bytes=cap)

        def write() -> Any:
            with engine.begin() as c:
                done = idempotency.begin(c, secret=secret, account_id=p.account_id, action="policy.create",
                                         key=idempotency_key, project_id=project,
                                         payload=documents.intake_fingerprint(
                                             asset_id=str(asset.asset_id), digest=accepted.digest,
                                             size=accepted.size_bytes, label=label))
                if (stored := done.stored()) is not None:
                    return done.replay(stored)
                written = policy_service.store(c, store=store, project_id=project, asset_id=str(asset.asset_id),
                                               label=label, accepted=accepted, actor_id=p.account_id)
                answer = {"id": str(written.artifact_version_id), "artifact_id": str(written.artifact_id),
                          "label": written.label, "digest": written.digest, "size_bytes": written.size_bytes,
                          "created_at": written.created_at.isoformat() if written.created_at else None}
                done.record(status_code=201, body=answer)
                return answer

        return await asyncio.to_thread(write)

    @app.get("/v1/projects/{project_id}/assets/{asset_id}/policies", response_model=PolicyListOut,
             description="One page of the policy versions stored against this asset, oldest first, with the cursor "
                         "that continues it. The asset is in the path for the same reason the create route puts it "
                         "there: the ownership check is the one every other project route makes, so a foreign project "
                         "or asset answers exactly what an id that never existed answers.",
             responses={
                 404: {"description": "The project or the asset is not the caller's: the same answer an id that never "
                                      "existed gets, so nothing is enumerated."},
                 422: {"description": "The cursor is not one this asset's policy list issued. It is refused as "
                                      "malformed rather than answered with another list's rows."},
             })
    def list_policies(project_id: str, asset_id: str, p: Principal = Depends(verify_principal_dep),
                      conn: Connection = Depends(d.conn_dep, scope="function"),
                      limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> PolicyListOut:
        """The policy versions this asset holds, one page at a time.

        Read through the same module that wrote them: a policy is an artifact version of kind policy against the asset,
        so the page comes from the listing that already knows how to page artifact versions, filtered to this asset and
        that kind before the limit rather than after it.
        """
        proj = project_for(conn, p, project_id)
        asset = assets.owned(conn, project_id=proj.id, asset_id=asset_id)
        rows, next_cursor = ingestion.page_artifacts(conn, project_id=proj.id, size=page_size(limits, limit),
                                                     cursor=cursor, secret=secret, kind="policy",
                                                     asset_id=asset.asset_id)
        return PolicyListOut(
            items=[PolicyListItem(id=str(row.version_id), label=row.label,
                                  created_at=row.created_at.isoformat() if row.created_at else None) for row in rows],
            next_cursor=next_cursor)
