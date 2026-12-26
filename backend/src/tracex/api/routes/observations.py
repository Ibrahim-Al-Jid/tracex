"""The observation import route: a request's records arrive as JSON and are written all or none (E1.3).

The body is a JSON envelope because each record has four parts and an array of bare objects would have nowhere to say
what the request is. Nothing in a record's content is read for meaning: it is stored as data, digested in the canonical
form the row records, and never executed or resolved.

The asset is in the path because an observation belongs to one, and because that keeps the ownership check the one every
other project route makes: ``project_for`` resolves the project, then the asset is read inside it, and a foreign project
and a nonexistent one answer the same 404.

An empty request is a success that writes nothing: ``{"records": []}`` is 201 with no rows and an empty record list.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.core.pagination import page_size
from tracex.modules.assets import service as assets
from tracex.modules.intake import observations as observation_service
from tracex.security.authorization import Principal


class RecordIn(BaseModel):
    """One observation as the caller declares it: what it came from, when, where, and its content."""

    source: str = Field(min_length=1, max_length=200, description="The system the observation came from.")
    captured_at: datetime = Field(description="When the source captured this record, with a timezone. A local time is "
                                              "refused: it names no instant.")
    environment: str = Field(min_length=1, max_length=100, description="Which environment it was captured in.")
    content: Any = Field(description="The observation itself, stored as data. Nothing reads it for meaning and "
                                     "nothing executes it.")


class ImportIn(BaseModel):
    """The request. An empty list is accepted and writes no row."""

    records: list[RecordIn] = Field(description="The records to import.")


class StoredRowOut(BaseModel):
    id: str
    source: str
    captured_at: datetime
    environment: str
    record_count: int
    content_bytes: int = Field(description="The canonical bytes this row's content is digested as.")
    content_digest: str = Field(description="SHA-256 of those bytes, hex.")
    created_at: datetime | None = None


class ImportOut(BaseModel):
    record_count: int = Field(description="How many records the request carried.")
    content_bytes_total: int = Field(description="The sum of the canonical content bytes of every record in the "
                                                 "request. The per-row field inside `records` is that row's own bytes.")
    records: list[StoredRowOut] = Field(description="The rows this import wrote. Empty when the request carried none.")


class ObservationListItem(BaseModel):
    """One row of the list: which observation this is, and not its content.

    The list is an index, so it carries the source, when the source captured it, the environment it came from, how many
    records that row holds and when it was written. Content, its bytes and its digest are the import's answer for the
    request that wrote them; a page that repeated them would be sending the observations themselves to render a list.
    """

    id: str
    source: str
    captured_at: datetime
    environment: str
    record_count: int
    created_at: datetime | None = None


class ObservationListOut(BaseModel):
    """One page of an asset's imported observations."""

    items: list[ObservationListItem]
    next_cursor: str | None = Field(default=None, description="Absent on the last page.")


def _response(written: list[Any], total_bytes: int) -> dict[str, Any]:
    """The answer an accepted import gives, in one place so a change to its shape is one edit."""
    return {"record_count": sum(row.record_count for row in written), "content_bytes_total": total_bytes,
            "records": [{"id": str(row.id), "source": row.source, "captured_at": row.captured_at.isoformat(),
                         "environment": row.environment, "record_count": row.record_count,
                         "content_bytes": row.content_bytes, "content_digest": row.content_digest,
                         "created_at": row.created_at.isoformat() if row.created_at else None} for row in written]}


def _fingerprint(records: list[Any]) -> dict[str, Any]:
    """The whole-request payload the `Idempotency-Key` is compared against, and nothing the server derives."""
    return {"records": [{"source": record.source, "captured_at": record.captured_at.isoformat(),
                         "environment": record.environment, "content": record.content} for record in records]}


def register(app: FastAPI, d: Deps) -> None:
    project_for, principal_dep, conn_dep, secret, limits = d.project_for, d.principal_dep, d.conn_dep, d.secret, d.limits

    @app.post("/v1/projects/{project_id}/assets/{asset_id}/observations", status_code=201, response_model=ImportOut,
              responses={
                  404: {"description": "The project or the asset is not the caller's: the same answer an id that never "
                                       "existed gets, so nothing is enumerated."},
                  409: {"description": "A record duplicates one already imported or one in this request, or the same "
                                       "`Idempotency-Key` arrived with a different request. Nothing is written."},
                  413: {"description": "The request is over one of three ceilings, and the refusal names which and "
                                       "its value: the raw body over `observations_max_request_bytes`, refused before "
                                       "the body is parsed; the cleaned content over `observations_max_bytes`; or more "
                                       "records than `observations_max_records`."},
              })
    def import_observations(project_id: str, asset_id: str, body: ImportIn,
                            idempotency_key: idempotency.IdempotencyKey,
                            p: Principal = Depends(principal_dep),
                            conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """Import every record, all of them or none.

        The whole request is validated and measured before the key is read, so a malformed or oversized request is
        refused the same way whether or not it would have replayed. The write is one transaction: a duplicate, a
        constraint or any other failure rolls every row back, and no path leaves a partial import.
        """
        proj = project_for(conn, p, project_id)
        asset = assets.owned(conn, project_id=proj.id, asset_id=asset_id)
        records = [observation_service.Record(source=record.source, captured_at=record.captured_at,
                                              environment=record.environment, content=record.content)
                   for record in body.records]
        observation_service.validate(records)
        total_bytes = observation_service.measure(records, max_bytes=limits.observations_max_bytes,
                                                  max_records=limits.observations_max_records)

        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="observation.import",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"asset_id": str(asset.asset_id), **_fingerprint(records)})
        if (stored := done.stored()) is not None:
            return done.replay(stored)

        written = observation_service.write(conn, project_id=proj.id, asset_id=str(asset.asset_id), records=records)
        observation_service.audit_import(conn, project_id=proj.id, actor_id=p.account_id, asset_id=asset.asset_id)
        answer = _response(written, total_bytes)
        done.record(status_code=201, body=answer)
        return answer

    @app.get("/v1/projects/{project_id}/assets/{asset_id}/observations", response_model=ObservationListOut,
             description="One page of the observations imported against this asset, oldest capture first, with the "
                         "cursor that continues it. The asset is in the path for the same reason the import puts it "
                         "there: the ownership check is the one every other project route makes, and a foreign project "
                         "or asset answers exactly what an id that never existed answers.",
             responses={
                 404: {"description": "The project or the asset is not the caller's: the same answer an id that never "
                                      "existed gets, so nothing is enumerated."},
                 422: {"description": "The cursor is not one this asset's list issued. It is refused as malformed "
                                      "rather than answered with another list's rows."},
             })
    def list_observations(project_id: str, asset_id: str, p: Principal = Depends(principal_dep),
                          conn: Connection = Depends(conn_dep, scope="function"),
                          limit: int | None = Query(default=None, ge=1), cursor: str | None = None
                          ) -> ObservationListOut:
        """What was imported against this asset, one page at a time, without the content."""
        proj = project_for(conn, p, project_id)
        asset = assets.owned(conn, project_id=proj.id, asset_id=asset_id)
        rows, next_cursor = observation_service.page(conn, project_id=proj.id, asset_id=asset.asset_id,
                                                     size=page_size(limits, limit), cursor=cursor, secret=secret)
        return ObservationListOut(
            items=[ObservationListItem(id=str(row.id), source=row.source, captured_at=row.captured_at,
                                       environment=row.environment, record_count=row.record_count,
                                       created_at=row.created_at) for row in rows],
            next_cursor=next_cursor)
