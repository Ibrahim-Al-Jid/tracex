"""The artifact-link route: one version refers to another, verified on arrival (P6.2).

A link belongs to the project and names both sides in its body, so the path is the project's collection rather than an
asset's: nesting it under one endpoint would imply an ownership the statement does not have, and the two sides may hang
off different assets.

Nothing here decides whether the statement holds. The route resolves the project, hands the pair to
``modules/intake/links.py``, and answers what came back: 201 when the pair is new, 200 when an existing row's verdict was
replaced. Every refusal is that module's, and a refusal writes nothing - neither a row nor a coverage record.

Repeating the same ordered pair is a fresh revalidation, not a cached replay: the two declared digests are compared
with the versions' stored digests as they stand at that moment, the row keeps its id and takes the verdict this request
produced, and the request writes its own audit event. The route therefore carries no Idempotency-Key, and a caller
repeating a request is asking for the verification again.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api.deps import Deps
from tracex.core.pagination import page_size
from tracex.modules.intake import links as link_service
from tracex.security.authorization import Principal


class LinkIn(BaseModel):
    """The pair and what the caller declares each side's digest to be."""

    left_artifact_version_id: str = Field(description="The version that does the referring.")
    right_artifact_version_id: str = Field(description="The version it refers to.")
    left_digest: str = Field(description="SHA-256 of the left version, as the caller believes it to be.")
    right_digest: str = Field(description="SHA-256 of the right version, as the caller believes it to be.")
    relation: str = Field(default="references",
                          description="What the link means. Only `references` is defined today.")


class LinkOut(BaseModel):
    """A stored link, as a caller sees it."""

    id: str
    left_artifact_version_id: str
    right_artifact_version_id: str
    left_digest: str
    right_digest: str
    state: str = Field(description="`verified` when both digests matched the stored versions, `mismatch` otherwise.")
    relation: str
    reason: str | None = Field(default=None, description="Why the link is not verified. Absent on a verified link.")
    created_at: str | None = None


class LinkListItem(BaseModel):
    """One row of the list: the statement and its verdict, without the digests the single-link answer carries.

    The list is a reader's index, so it carries the least it needs: which two versions, what the relation is, the verdict
    and the reason, and when it was recorded. The digests are what the create route compared and answered for that one
    pair; repeating them on every row is data the list does not use, and the shape here is deliberately its own rather
    than the create route's model.
    """

    id: str
    left_artifact_version_id: str
    right_artifact_version_id: str
    relation: str
    state: str
    reason: str | None = None
    created_at: str | None = None


class LinkListOut(BaseModel):
    """One page of a project's links."""

    items: list[LinkListItem]
    next_cursor: str | None = Field(default=None, description="Absent on the last page.")


def register(app: FastAPI, d: Deps) -> None:
    project_for, principal_dep, conn_dep, limits = d.project_for, d.principal_dep, d.conn_dep, d.limits

    @app.get("/v1/projects/{project_id}/artifact-links", response_model=LinkListOut,
             description="One page of the links recorded in this project, oldest first, with the cursor that continues "
                         "it. The same principal and the same project scoping the create route uses: a project that is "
                         "not the caller's answers exactly what an id that never existed gets, so nothing is "
                         "enumerated, and the cursor is bound to this list and this project.",
             responses={
                 404: {"description": "The project is not the caller's: the same answer an id that never existed gets, "
                                      "so nothing is enumerated."},
                 422: {"description": "The cursor is not one this list issued, for this project. It is refused as "
                                      "malformed rather than answered with another list's rows."},
             })
    def list_links(project_id: str, p: Principal = Depends(principal_dep),
                   conn: Connection = Depends(conn_dep, scope="function"),
                   limit: int | None = Query(default=None, ge=1), cursor: str | None = None) -> LinkListOut:
        """The links a project holds, one page at a time.

        Read through the module that writes them, so a page is the stored verdicts as they stand: a pair re-verified
        since it was linked carries the latest verdict, because that is what the row holds.
        """
        proj = project_for(conn, p, project_id)
        rows, next_cursor = link_service.page(conn, project_id=proj.id, size=page_size(limits, limit), cursor=cursor,
                                              secret=d.secret)
        return LinkListOut(items=[LinkListItem(id=str(link.link_id),
                                               left_artifact_version_id=str(link.left_artifact_version_id),
                                               right_artifact_version_id=str(link.right_artifact_version_id),
                                               relation=link.relation, state=link.state, reason=link.reason,
                                               created_at=link.created_at.isoformat() if link.created_at else None)
                                 for link in rows],
                           next_cursor=next_cursor)

    @app.post("/v1/projects/{project_id}/artifact-links", status_code=201, response_model=LinkOut,
              description="Record that one artifact version refers to another, and answer the verdict the stored "
                          "digests give. A new pair is 201; the same ordered pair again is a fresh revalidation and "
                          "answers 200 on the same row and the same id with the verdict this request produced, "
                          "writing a new audit event each time - it is never a cached replay of an earlier response, "
                          "which is why the route takes no Idempotency-Key.",
              responses={
                  # The other half of what this route answers. 201 is the decorator's own status and carries the model;
                  # a repeat of the same ordered pair is a fresh revalidation on the same row, so it answers 200 with
                  # that model, and leaving it out would have the document promise 201 for a request that gets 200.
                  200: {"model": LinkOut,
                        "description": "The pair was already stored, so this request revalidated it: the same id, with "
                                       "the verdict these digests gave. `state` is `verified` when both declared "
                                       "digests matched the stored versions and `mismatch` otherwise, and a new audit "
                                       "event records the second read."},
                  404: {"description": "The project is not the caller's: the same answer an id that never existed gets, "
                                       "so nothing is enumerated."},
                  422: {"description": "A side is not in this project, is superseded, is the same version twice, or a "
                                       "digest or relation is not one this route accepts. Nothing is written."},
              })
    def create_link(project_id: str, body: LinkIn, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """Record that one artifact version refers to another, with the verdict the digests support.

        201 when the pair is new, 200 when an existing row's verdict was replaced: the pair is the row, so a second
        statement about it updates that row rather than growing a history. A verified link carries no reason; anything
        else carries the one that says which side disagreed.
        """
        proj = project_for(conn, p, project_id)
        link, created = link_service.verify(
            conn, project_id=proj.id, left_artifact_version_id=body.left_artifact_version_id,
            right_artifact_version_id=body.right_artifact_version_id, left_digest=body.left_digest,
            right_digest=body.right_digest, actor_id=p.account_id, relation=body.relation)
        view = LinkOut(id=str(link.link_id), left_artifact_version_id=str(link.left_artifact_version_id),
                       right_artifact_version_id=str(link.right_artifact_version_id), left_digest=link.left_digest,
                       right_digest=link.right_digest, state=link.state, relation=link.relation, reason=link.reason,
                       created_at=link.created_at.isoformat() if link.created_at else None)
        return JSONResponse(status_code=201 if created else 200, content=view.model_dump())
