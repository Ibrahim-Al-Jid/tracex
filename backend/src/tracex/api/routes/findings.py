"""Finding routes: one scan's findings, one finding, and the project owner's priority override.

Every answer carries a locator and a digest. The code a finding points at is in the report body, not here.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from tracex.api import idempotency
from tracex.api.deps import Deps
from tracex.api.schemas.evidence import EvidenceOut
from tracex.core.errors import NotFound, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.pagination import page_size
from tracex.modules.findings import dispositions
from tracex.modules.findings import service as findings
from tracex.modules.findings.projection import finding_view
from tracex.modules.reviews.service import find_scan
from tracex.modules.risk.overrides import OverrideError, OverrideNotFound, set_override
from tracex.security.authorization import Principal


class DispositionOut(BaseModel):
    state: str
    reason: str
    expires_at: str | None
    cause: str  # "owner" for a decision, "regressed" for the run that observed a fixed finding again
    at: str


class FindingOut(BaseModel):
    finding_id: str
    occurrence_id: str
    weakness_id: str
    validation_state: str
    observation_state: str
    severity: str
    priority: str
    confidence: str | None  # the policy's band ("low", "medium", "high"), not a number
    score: float | None
    evidence: list[EvidenceOut]
    disposition: DispositionOut | None  # null until the owner decides; an expired accepted risk reads as open


class FindingListOut(BaseModel):
    items: list[FindingOut]
    next_cursor: str | None
    scan_state: str


class OverrideIn(BaseModel):
    priority: Literal["P0", "P1", "P2", "P3", "excluded"] | None  # null removes the override
    reason: str = Field(min_length=3, max_length=500)


class DispositionIn(BaseModel):
    state: Literal["open", "false_positive", "accepted_risk", "fixed"]
    reason: str = Field(min_length=3, max_length=500)
    expires_at: str | None = None  # only an accepted risk carries one: an ISO-8601 instant with its offset


class OverrideOut(BaseModel):
    finding_id: str
    priority: str | None
    reason: str
    applies_from: str


def _expiry(value: str | None) -> datetime | None:
    """The instant an accepted risk stops applying. A client sends ISO-8601; a value that is not one is refused rather
    than silently dropped, because an accepted risk with no expiry is the thing the owner did not ask for.

    A value with no offset is refused too. It used to be read as UTC, which is a guess about which timezone the caller
    meant, and a wrong one by up to fourteen hours at the extremes: ``2027-01-01T00:00:00`` sent from Cairo, meaning
    midnight there, was read as midnight UTC - two hours later than the instant it names - so a risk the owner ended at
    midnight kept applying until 02:00. Every client this repository ships sends an offset - the dispositions control
    sends a ``Z`` instant - so nothing that works today stops working, and a direct API caller is told to say which
    timezone they meant instead of being guessed at."""
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise Unprocessable("expires_at must be an ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        raise Unprocessable("expires_at must carry a timezone offset, such as 2027-01-01T00:00:00Z")
    return parsed


def register(app: FastAPI, d: Deps) -> None:
    principal_dep, conn_dep, project_for = d.principal_dep, d.conn_dep, d.project_for
    limits, secret = d.limits, d.secret

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings", response_model=FindingListOut)
    def list_findings(project_id: str, scan_id: str, p: Principal = Depends(principal_dep),
                      conn: Connection = Depends(conn_dep, scope="function"), limit: int | None = Query(default=None, ge=1),
                      cursor: str | None = None) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        rows, next_cursor = findings.page(conn, project_id=proj.id, run_id=v.run_id, size=page_size(limits, limit),
                                          cursor=cursor, secret=secret)
        decided = dispositions.current_for(conn, proj.id, [f.finding_id for f in rows], d.now())
        return {"items": [finding_view(f, decided.get(str(f.finding_id))) for f in rows],
                "next_cursor": next_cursor, "scan_state": v.state}

    @app.put("/v1/projects/{project_id}/findings/{finding_id}/override", response_model=OverrideOut)
    def override_finding(project_id: str, finding_id: str, body: OverrideIn, idempotency_key: idempotency.IdempotencyKey,
                         p: Principal = Depends(principal_dep), conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """The project owner sets, changes or removes the priority of one finding, with a reason (risk-policy-3).

        It is recorded as a new row and applies to the assessments of later scans. A stored assessment is never edited.
        """
        proj = project_for(conn, p, project_id)
        fid = parse_id(finding_id)
        if fid is None:
            raise NotFound()
        reason = body.reason.strip()
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="finding.override", key=idempotency_key,
                                 project_id=proj.id, payload={"finding_id": str(fid), "priority": body.priority, "reason": reason})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        try:
            set_override(conn, proj.id, fid, body.priority, reason, p.account_id)
        except OverrideNotFound as exc:
            raise NotFound() from exc
        except OverrideError as exc:
            raise Unprocessable(str(exc)) from exc
        view = {"finding_id": str(fid), "priority": body.priority, "reason": reason, "applies_from": "next_scan"}
        done.record(status_code=200, body=view)
        return view

    @app.put("/v1/projects/{project_id}/findings/{finding_id}/disposition", response_model=DispositionOut)
    def disposition_finding(project_id: str, finding_id: str, body: DispositionIn,
                            idempotency_key: idempotency.IdempotencyKey, p: Principal = Depends(principal_dep),
                            conn: Connection = Depends(conn_dep, scope="function")) -> Any:
        """The project owner says what one finding is: a false positive, an accepted risk, fixed, or open again.

        Every decision is a row, with the actor, the reason and the time; nothing rewrites an earlier one. An accepted
        risk may carry an expiry, after which the finding reads as open again on its own.
        """
        proj = project_for(conn, p, project_id)
        fid = parse_id(finding_id)
        if fid is None:
            raise NotFound()
        reason = body.reason.strip()
        now = d.now()
        expires_at = _expiry(body.expires_at)
        done = idempotency.begin(conn, secret=secret, account_id=p.account_id, action="finding.disposition",
                                 key=idempotency_key, project_id=proj.id,
                                 payload={"finding_id": str(fid), "state": body.state, "reason": reason,
                                          "expires_at": body.expires_at})
        if (stored := done.stored()) is not None:
            return done.replay(stored)
        try:
            decision = dispositions.set_disposition(conn, proj.id, fid, state=body.state, reason=reason,
                                                    actor_id=p.account_id, now=now, expires_at=expires_at)
        except dispositions.DispositionNotFound as exc:
            raise NotFound() from exc
        except dispositions.DispositionError as exc:
            raise Unprocessable(str(exc)) from exc
        view = {"state": decision.state, "reason": decision.reason,
                "expires_at": decision.expires_at.isoformat() if decision.expires_at else None,
                "cause": decision.cause, "at": decision.at.isoformat()}
        done.record(status_code=200, body=view)
        return view

    @app.get("/v1/projects/{project_id}/scans/{scan_id}/findings/{finding_id}", response_model=FindingOut)
    def get_finding(project_id: str, scan_id: str, finding_id: str, p: Principal = Depends(principal_dep),
                    conn: Connection = Depends(conn_dep, scope="function")) -> dict[str, Any]:
        proj = project_for(conn, p, project_id)
        v = find_scan(conn, proj.id, scan_id)
        # One finding is one row plus its evidence: the run's other findings are never read for this route.
        one = findings.find(conn, project_id=proj.id, run_id=v.run_id, finding_id=parse_id(finding_id) or uuid.UUID(int=0))
        decided = dispositions.current_for(conn, proj.id, [one.finding_id], d.now())
        return finding_view(one, decided.get(str(one.finding_id)))
