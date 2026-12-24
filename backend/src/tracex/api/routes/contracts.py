"""The contract route: an OpenAPI document arrives as a stream and leaves as an artifact version (E1.2).

The document is the body, not a field of one. A contract can be megabytes of JSON and the envelope refuses anything over
1 MiB before a route reads it, so the bytes arrive the way an archive does: streamed, spooled, and refused the moment
they pass the configured ceiling. Nothing is held whole in memory, and no database connection is held while the client
is still sending.

The asset is in the path because a contract belongs to one, and because it keeps the ownership check the same one every
other project route makes: ``project_for`` resolves the project, then the asset is read inside it, and a foreign project
and a nonexistent one answer the same 404.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.errors import PayloadTooLarge
from tracex.modules.assets import service as assets
from tracex.modules.ingestion.spool import spool_body
from tracex.modules.intake import contracts as contract_service
from tracex.modules.intake import documents
from tracex.security.authorization import Principal


class ContractOut(BaseModel):
    """What a stored contract is, as a caller sees it. The bytes are not in the answer; the digest identifies them."""

    id: str = Field(description="The artifact version that holds the document.")
    artifact_id: str
    label: str
    digest: str = Field(description="SHA-256 of the accepted bytes, hex.")
    size_bytes: int
    created_at: str | None = None


def register(app: FastAPI, d: Deps) -> None:
    limits, store, project_for, verify_principal_dep = d.limits, d.store, d.project_for, d.verify_principal_dep
    engine, secret = d.engine, d.secret

    @app.post("/v1/projects/{project_id}/assets/{asset_id}/contracts", status_code=201,
              response_model=ContractOut,
              # The two answers this route gives that the generator has no rule for. `api/contract.py` declares 500, 413,
              # 403, 429, 401 and 503 from its own lists and leaves 404 and 409 to the route, because whether a route has
              # an object in its path or an idempotency key is something only the route knows. Declaring them here is
              # what puts them in the published document, and `_bind_error_body` gives them the one error envelope; every
              # other operation in the API still omits them, which is a repo-wide question rather than this batch's.
              responses={
                  404: {"description": "The project or the asset is not the caller's: the same answer an id that never "
                                       "existed gets, so nothing is enumerated."},
                  409: {"description": "The same `Idempotency-Key` with a different request."},
              },
              # The body is the document, and the contract says so: an operation that declares no body cannot say what
              # it accepts or that it refuses one over the cap, and this route does both. `application/json` rather
              # than a byte-stream type because a contract is a JSON document; the bytes are read unparsed from the
              # stream, so declaring the media type changes nothing about how they are stored. The size answer (413)
              # is derived from this declaration by `api/contract.py`, so the contract names the refusal the route
              # gives instead of leaving a client to discover it. The sibling raw-stream route
              # (`PUT .../upload-intents/{intent_id}/content`) declares neither yet; that file is not this batch's.
              openapi_extra={"requestBody": {
                  "required": True,
                  "content": {"application/json": {
                      # `additionalProperties: true` is what makes this an open document rather than an empty
                      # object: without it a schema with no `properties` generates `Record<string, never>` in the
                      # TypeScript types, which says a contract has no members at all. Nothing here constrains what
                      # the document contains, because nothing parses it beyond JSON and its references.
                      "schema": {"type": "object", "additionalProperties": True,
                                 "description": "The OpenAPI document itself, sent as JSON bytes and stored as the "
                                                "bytes that arrived. The digest in the answer is taken over exactly "
                                                "those bytes: nothing is re-encoded, re-serialised or normalised on the "
                                                "way in or out."},
                  }},
                  "description": "The document itself, not a field of an envelope. Streamed and refused with 413 "
                                 "above `openapi_or_policy_bytes`.",
              }})
    async def store_contract(project_id: str, asset_id: str, request: Request,
                             idempotency_key: idempotency.IdempotencyKey,
                             label: str = Query(min_length=1, max_length=200,
                                                description="What this contract version is called."),
                             p: Principal = Depends(verify_principal_dep)) -> Any:
        """Store the OpenAPI document in the body as an artifact version of kind ``openapi``.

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
            # none, so the refusal is restated with the limit that refused it and both numbers. The status and the
            # code are the spooler's, unchanged.
            raise PayloadTooLarge(
                f"A document is at most {cap} bytes ({documents.LIMIT_NAME}); the one sent is larger.") from exc
        try:
            body = spooled.file.read()
        finally:
            spooled.file.close()

        accepted = await asyncio.to_thread(contract_service.accept, body,
                                           max_bytes=limits.openapi_or_policy_bytes)

        def write() -> Any:
            with engine.begin() as c:
                done = idempotency.begin(c, secret=secret, account_id=p.account_id, action="contract.create",
                                         key=idempotency_key, project_id=project,
                                         payload=documents.intake_fingerprint(
                                             asset_id=str(asset.asset_id), digest=accepted.digest,
                                             size=accepted.size_bytes, label=label))
                if (stored := done.stored()) is not None:
                    return done.replay(stored)
                written = contract_service.store(c, store=store, project_id=project, asset_id=str(asset.asset_id),
                                                 label=label, accepted=accepted, actor_id=p.account_id)
                answer = {"id": str(written.artifact_version_id), "artifact_id": str(written.artifact_id),
                          "label": written.label, "digest": written.digest, "size_bytes": written.size_bytes,
                          "created_at": written.created_at.isoformat() if written.created_at else None}
                done.record(status_code=201, body=answer)
                return answer

        return await asyncio.to_thread(write)
