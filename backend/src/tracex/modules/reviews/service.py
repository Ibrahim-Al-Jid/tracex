"""The scan domain: creating a scan, reading its progress, cancelling it, and reading its report.

The route module above this one owns HTTP: it resolves the project the caller may see, decodes the query parameters,
plays back an idempotent retry and turns the values here into response models. Everything that decides what a scan is -
which review run a request means, whether a scan may start, what a cancel does to the stages, which stored body the
status and the report are allowed to show - lives here, so a second caller (a worker, a CLI, a test) does not have to
re-derive it or reach into the API to get it right.

Nothing here imports the API, and nothing here decides a status code: failures are raised as domain errors and the
transport maps them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Conflict, NotFound, QuotaExceeded, Unprocessable
from tracex.core.ids import parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.infrastructure.database.schema import SOURCE_ARTIFACT_KINDS
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability.logging import request_id_var
from tracex.modules.model_connections import selection
from tracex.modules.reviews import runs
from tracex.modules.reviews import stages as stage_rows
from tracex.modules.reviews import status as pub
from tracex.modules.reviews.coverage import coverage_from_rows
from tracex.modules.reviews.report import ReportIntegrity, ReportStorageUnsupported, load_report
from tracex.security import audit


@dataclass(frozen=True)
class Scan:
    """One scan as the domain sees it. ``state`` is already the public state; ``raw_state`` never leaves the server."""

    review_id: Any
    run_id: Any
    state: str
    message: str
    raw_state: str
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class ScanListItem:
    scan_id: str
    state: str
    message: str
    ended_at: datetime | None


@dataclass(frozen=True)
class ScanStatus:
    """What a client may know about a scan in flight: its state, its stages, and the coverage of a published report."""

    scan: Scan
    message: str
    partial: bool
    failure: dict[str, Any] | None
    stages: list[dict[str, Any]]
    agents: list[dict[str, Any]]
    activity: list[dict[str, Any]]
    coverage: dict[str, Any] | None
    report_available: bool
    #: The snapshot the run published against, once it has published: the digest the report names, available without
    #: reading the report body. Null while the review is still running.
    snapshot_digest: str | None


@dataclass(frozen=True)
class Evidence:
    """Locators and digests only: this is what the findings API returns.

    The report body is where the snippet lives - it is stored at publish and the PDF prints it - so nothing here carries
    one, and nothing here says one does not exist.
    """

    evidence_id: str
    locator: dict[str, Any]
    content_digest: str
    source_kind: str


def find_scan(conn: Connection, project_id: Any, scan_id: str) -> Scan:
    """The latest attempt of the scan the caller named, or ``NotFound`` for anything they may not see."""
    sid = parse_id(scan_id)
    row = conn.execute(
        text("SELECT r.id AS review_id, rr.id AS run_id, rr.state, rr.started_at, rr.ended_at FROM reviews r JOIN review_runs rr "
             "ON rr.review_id=r.id AND rr.project_id=r.project_id WHERE r.id=:s AND r.project_id=:p "
             "ORDER BY rr.attempt DESC LIMIT 1"), {"s": sid, "p": project_id}).first() if sid else None
    if row is None:
        raise NotFound()
    state = pub.public_run_state(row.state)
    return Scan(row.review_id, row.run_id, state, pub.run_message(state), row.state, row.started_at, row.ended_at)


def lock_account(conn: Connection, account_id: Any) -> None:
    """Serialise scan creation per account, so the active-scan limit and the idempotency key hold under concurrency."""
    conn.execute(text("SELECT id FROM accounts WHERE id=:a FOR UPDATE"), {"a": account_id})


def page(conn: Connection, *, project_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[ScanListItem], str | None]:
    """One page of a project's scans, newest last, with the cursor that continues it."""
    scope = f"scans:{project_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT r.id AS review_id, r.created_at, rr.state, rr.ended_at FROM reviews r "
             "JOIN LATERAL (SELECT state, ended_at FROM review_runs x WHERE x.review_id=r.id AND x.project_id=r.project_id "
             "ORDER BY x.attempt DESC LIMIT 1) rr ON true WHERE r.project_id=:p "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (r.created_at, r.id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY r.created_at, r.id LIMIT :l"),
        {"p": project_id, "l": size + 1, "ts": after[0] if after else None, "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.review_id)])
    return ([ScanListItem(scan_id=str(r.review_id), state=pub.public_run_state(r.state), message=pub.run_message(r.state),
                          ended_at=r.ended_at) for r in found.rows], found.next_cursor)


def create(conn: Connection, *, account_id: Any, project_id: Any, asset_id: Any, limits: Limits, limiter: Any,
           digest: str, key: str, model_connection_id: str | None = None,
           selected_model: dict[str, Any] | None = None) -> Any:
    """Start a scan of one asset and return the review id. The caller has already locked the account and checked the key.

    ``digest`` is the idempotency digest of the request, recorded on the review so a retry with the same key and a
    different body cannot create a second review.

    The run also records the model connection it was created with (D5). The caller opts in per scan by naming the
    connection (``model_connection_id``); it is checked here (404 not the account's or revoked, 422 not ready) before
    anything is stored. A scan that names none is deterministic only: the worker sees no connection and skips the
    specialist stage with ``model_not_configured``.
    """
    # Only a source artifact can be reviewed, and that is settled before any quota is spent: an OpenAPI contract or a
    # policy is a declared intake artifact (SOURCE_ARTIFACT_KINDS in infrastructure/database/schema.py), and a review
    # that pinned one would take an active-review slot and a scan rate-limit token and then fail in the worker at the
    # archive validator (`archive_rejected`). Nothing below this point is reached by a request that cannot produce a
    # review.
    #
    # The version is chosen here, once, and recorded against the scope. A worker that claims the job later must analyse
    # the version this request named, not whichever upload happens to be newest by then: an upload between the request
    # and the claim would otherwise change what the report describes, and nothing afterwards could say so.
    version = conn.execute(
        text("SELECT av.id FROM artifacts a JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
             "WHERE a.asset_id=:a AND a.project_id=:p AND a.kind = ANY(CAST(:kinds AS text[])) "
             "ORDER BY av.created_at DESC, av.seq DESC LIMIT 1"),
        {"a": asset_id, "p": project_id, "kinds": list(SOURCE_ARTIFACT_KINDS)}).scalar()
    if version is None:
        raise Unprocessable("The asset has no uploaded source artifact.")
    limiter.check("scan", str(account_id))
    active = conn.execute(
        text("SELECT count(*) FROM review_runs rr JOIN reviews r ON r.id=rr.review_id AND r.project_id=rr.project_id "
             "JOIN projects pr ON pr.id=r.project_id WHERE pr.account_id=:a AND rr.state NOT IN "
             "('completed','partial','failed','cancelled')"), {"a": account_id}).scalar_one()
    if active >= limits.active_reviews_per_account:
        raise QuotaExceeded("Too many active scans.")
    # Checked before anything is written, so a refused connection leaves no review behind.
    pinned = selection.pin_for_scan(conn, account_id, model_connection_id)
    rid = conn.execute(
        text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) VALUES (:p,:d,:k,:a) "
             "ON CONFLICT (project_id,requested_by,idempotency_key) DO NOTHING RETURNING id"),
        {"p": project_id, "d": digest, "k": key, "a": account_id}).scalar()
    if rid is None:  # defensive: the account lock above already serialises this key
        raise Conflict("A request with this Idempotency-Key is in progress.")
    run = conn.execute(
        text("INSERT INTO review_runs(project_id,review_id,model_connection_id,selected_model) "
             "VALUES (:p,:r,:m,CAST(:selected AS jsonb)) RETURNING id"),
        {"p": project_id, "r": rid, "m": pinned.connection_id if pinned is not None else None,
         "selected": json.dumps(selected_model) if selected_model is not None else None}).scalar_one()
    # The manifest records the configuration this request applied: the limits digest here, and the rule-pack and
    # tool-version digest of each tool run in tool_runs.config_digest (blueprint 03). The run points at its manifest
    # (review_runs.manifest_id) and the report carries it.
    manifest_id = conn.execute(
        text("INSERT INTO run_manifests(project_id,run_id,schema_version,classifier_version,versions,budgets,config_digest) "
             "VALUES (:p,:r,1,'foundation-0',CAST(:v AS jsonb),CAST(:b AS jsonb),:d) RETURNING id"),
        {"p": project_id, "r": run, "v": json.dumps({"limits": limits.version}),
         "b": json.dumps(limits.model_dump(by_alias=True)),
         "d": hashlib.sha256(limits.model_dump_json().encode()).hexdigest()}).scalar_one()
    conn.execute(text("UPDATE review_runs SET manifest_id=:m WHERE id=:r AND project_id=:p"),
                 {"m": manifest_id, "r": run, "p": project_id})
    scope = conn.execute(
        text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a) RETURNING id"),
        {"p": project_id, "r": run, "a": asset_id}).scalar_one()
    conn.execute(
        text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
             "VALUES (:p,:r,:s,:v,'source')"),
        {"p": project_id, "r": run, "s": scope, "v": version})
    # The contracts and policies the owner declared for the project, recorded on the same scope so the report can
    # carry them. Written here, with the pin, so they describe the review that was asked for and not whatever is
    # uploaded by the time a worker claims it (TRX-10).
    runs.attach_declared(conn, project_id=project_id, run_id=run, scope_id=scope)
    stage_rows.queue(conn, project_id, run)  # every stage is visible as queued from the moment the scan exists
    # The id of the request that created the job, so the worker's log can name it (the default "-" means no request).
    origin = request_id_var.get()
    conn.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key,request_id) VALUES (:p,:r,:k,:q)"),
                 {"p": project_id, "r": run, "k": f"run:{run}", "q": None if origin == "-" else origin})
    audit.record(conn, event_type="scan.create", outcome="allowed", actor_id=account_id, project_id=project_id,
                 target_id=str(rid))
    return rid


def status(conn: Connection, *, project_id: Any, scan: Scan, audit_denied: Any, actor_id: Any) -> ScanStatus:
    """The public activity projection: fixed vocabulary, allowlisted messages, no internal identifiers or raw output."""
    views = [pub.stage_view(r) for r in stage_rows.rows(conn, project_id, scan.run_id)]
    # report_available means "a report exists", not "a report could be served here". A row that is stored out of
    # line or fails its digest is still present, and answering false would tell a client the scan produced no
    # report while /report answers report_integrity for the same run: two different answers to the same question.
    report_available = conn.execute(text("SELECT 1 FROM reports WHERE run_id=:r AND project_id=:p"),
                                    {"r": scan.run_id, "p": project_id}).first() is not None
    # Coverage is one indexed read of the rows the run wrote, not a parse of the whole report body on every poll. A
    # report published before those rows were written has only its body, so the body is read then; a run whose body
    # carries no coverage either answers null, which is the client's "coverage unknown" rather than a silent zero.
    coverage_rows_ = conn.execute(
        text("SELECT check_id, target, state, reason, eligible_count, reviewed_count, config_path FROM coverage_records "
             "WHERE project_id=:p AND run_id=:r"), {"p": project_id, "r": scan.run_id}).all()
    coverage = coverage_from_rows(coverage_rows_) if coverage_rows_ else None
    if coverage is None:
        try:
            body, _digest = load_report(conn, project_id, scan.run_id, scan.state, audit_denied=audit_denied,
                                        actor_id=actor_id, target=str(scan.review_id))
        except (Conflict, ReportIntegrity, ReportStorageUnsupported):
            pass
        else:
            coverage = json.loads(body).get("coverage")
    cancelled_at = scan.ended_at if scan.state == "cancelled" else None
    agents = [pub.agent_view(r, cancelled_at) for r in conn.execute(
        text("SELECT agent_id,state,reason,started_at,ended_at,usage FROM ("
             "SELECT DISTINCT ON (unit_id) agent_id,state,reason,started_at,ended_at,usage,created_at FROM agent_runs "
             "WHERE project_id=:p AND run_id=:r AND agent_id IS NOT NULL ORDER BY unit_id, attempt DESC) latest "
             "ORDER BY agent_id, created_at"), {"p": project_id, "r": scan.run_id}).all()]
    # Persisted model-unit activity (D6, TRX-05): one item per unit, from the same rows the worker wrote, so a reload
    # shows exactly what the run recorded. Rows without a unit id predate D6's activity records and are not projected.
    agent_rows = conn.execute(
        text("SELECT unit_id, profile_version, state, reason, attempt, created_at, updated_at "
             "FROM agent_runs WHERE project_id=:p AND run_id=:r AND unit_id IS NOT NULL AND agent_id IS NULL "
             "ORDER BY unit_id, attempt"), {"p": project_id, "r": scan.run_id}).all()
    by_unit: dict[str, list[Any]] = {}
    for row in agent_rows:
        by_unit.setdefault(row.unit_id, []).append(row)
    activity = [pub.unit_view(unit, rows, cancelled_at) for unit, rows in sorted(by_unit.items())]
    snapshot_digest = conn.execute(
        text("SELECT ss.normalized_digest FROM run_scopes s JOIN source_snapshots ss "
             "ON ss.id=s.snapshot_id AND ss.project_id=s.project_id WHERE s.project_id=:p AND s.run_id=:r"),
        {"p": project_id, "r": scan.run_id}).scalar()
    return ScanStatus(scan=scan, message=pub.run_message(scan.state), partial=scan.state == "partial",
                      failure=pub.failure_view(views) if scan.state == "failed" else None, stages=views,
                      agents=agents, activity=activity, coverage=coverage, report_available=report_available,
                      snapshot_digest=snapshot_digest)


def find_evidence(conn: Connection, *, project_id: Any, scan: Scan, evidence_id: str) -> Evidence:
    """One evidence row of this run, or ``NotFound`` for an id that is not this project's or not this run's."""
    eid = parse_id(evidence_id)
    row = conn.execute(
        text("SELECT id,locator,content_digest,source_kind FROM evidence WHERE project_id=:p AND run_id=:r AND id=:e"),
        {"p": project_id, "r": scan.run_id, "e": eid}).first() if eid else None
    if row is None:
        raise NotFound()
    return Evidence(evidence_id=str(row.id), locator=row.locator, content_digest=row.content_digest,
                    source_kind=row.source_kind)


def cancel(conn: Connection, *, project_id: Any, scan: Scan, now: datetime, actor_id: Any) -> None:
    """Cancel a scan that has not finished. A finished scan is a ``Conflict``: it cannot be un-finished.

    The row is locked before its state is read, so two cancels cannot both decide the scan was still open, and the
    stages are closed in the same transaction as the run.
    """
    locked = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": scan.run_id}).scalar_one()
    if locked in ("completed", "partial", "failed", "cancelled"):
        raise Conflict("The scan already finished.")
    runs.mark_cancelled(conn, scan.run_id, now)
    # The stages say the same thing as the run: nothing that has not finished is left queued or running.
    stage_rows.cancel_open(conn, project_id, scan.run_id, now)
    # And so does the job: a cancelled scan leaves no claimable row behind, and a worker that already holds the claim
    # finds it cancelled and writes nothing more.
    leases.cancel_for_run(conn, project_id, scan.run_id)
    audit.record(conn, event_type="scan.cancel", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(scan.review_id))


def report_body(conn: Connection, *, project_id: Any, scan: Scan, audit_denied: Any, actor_id: Any) -> str:
    """The digest-checked public report of this run."""
    body, _digest = load_report(conn, project_id, scan.run_id, scan.state, audit_denied=audit_denied,
                                actor_id=actor_id, target=str(scan.review_id))
    return body
