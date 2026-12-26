"""Direct-SQL builders used by schema tests (services have their own fixtures)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class KeyedClient(TestClient):
    """A test client that behaves like a correct caller.

    Every side-effect mutation carries a fresh Idempotency-Key (ADR-026), so a test that is not about
    idempotency does not have to invent one. A test that is about idempotency passes its own key in
    ``headers``, which is kept as it is.
    """

    def request(self, method: str, url: str, **kwargs: Any) -> Any:  # noqa: ANN401
        if method.upper() not in SAFE_METHODS:
            headers = dict(kwargs.pop("headers", None) or {})
            headers.setdefault("Idempotency-Key", uuid.uuid4().hex)
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


def make_world(
    engine: Engine,
    *,
    with_second_run: bool = False,
    with_job: bool = False,
    with_artifact_version: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with engine.begin() as c:
        out["account_id"] = c.execute(
            text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"), {"s": uuid.uuid4().hex}
        ).scalar_one()
        out["project_id"] = c.execute(
            text("INSERT INTO projects(account_id,name) VALUES (:a,'p') RETURNING id"), {"a": out["account_id"]}
        ).scalar_one()
        p = out["project_id"]
        out["asset_id"] = c.execute(
            text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source','repo') RETURNING id"), {"p": p}
        ).scalar_one()
        out["review_id"] = c.execute(
            text(
                "INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                "VALUES (:p,'d','idem-key-0001',:a) RETURNING id"
            ),
            {"p": p, "a": out["account_id"]},
        ).scalar_one()
        out["run_id"] = c.execute(
            text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
            {"p": p, "r": out["review_id"]},
        ).scalar_one()
        out["scope_id"] = c.execute(
            text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a) RETURNING id"),
            {"p": p, "r": out["run_id"], "a": out["asset_id"]},
        ).scalar_one()
        if with_second_run:
            out["run2_id"] = c.execute(
                text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,2) RETURNING id"),
                {"p": p, "r": out["review_id"]},
            ).scalar_one()
        if with_job:
            c.execute(
                text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,'job-key-1')"),
                {"p": p, "r": out["run_id"]},
            )
        if with_artifact_version:
            art = c.execute(
                text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                {"p": p, "a": out["asset_id"]},
            ).scalar_one()
            out["artifact_version_id"] = c.execute(
                text(
                    "INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                    "VALUES (:p,:a,'k','v1',:d,10) RETURNING id"
                ),
                {"p": p, "a": art, "d": "b" * 64},
            ).scalar_one()
            # The scope's pin, as the review service writes it: the version this run analyses.
            c.execute(
                text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                     "VALUES (:p,:r,:s,:v,'source')"),
                {"p": p, "r": out["run_id"], "s": out["scope_id"], "v": out["artifact_version_id"]},
            )
    return out


def pin_scope(conn: Any, *, project_id: Any, run_id: Any, artifact_version_id: Any = None) -> Any:
    """Point a run's scope at the artifact version it scans, the way the review service does when it creates one.

    A fixture that builds a run by hand has to write this row too: a run without a pin is a broken run, not a run whose
    version is decided later.
    """
    scope = conn.execute(text("SELECT id FROM run_scopes WHERE project_id=:p AND run_id=:r"),
                         {"p": project_id, "r": run_id}).scalar_one()
    version = artifact_version_id
    if version is None:
        version = conn.execute(
            text("SELECT av.id FROM run_scopes s JOIN artifacts a ON a.asset_id=s.asset_id AND a.project_id=s.project_id "
                 "JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
                 "WHERE s.project_id=:p AND s.run_id=:r ORDER BY av.created_at DESC, av.id DESC LIMIT 1"),
            {"p": project_id, "r": run_id}).scalar_one()
    conn.execute(text("DELETE FROM scope_artifacts WHERE project_id=:p AND run_id=:r AND role='source'"),
                 {"p": project_id, "r": run_id})
    conn.execute(text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                      "VALUES (:p,:r,:s,:v,'source')"),
                 {"p": project_id, "r": run_id, "s": scope, "v": version})
    return version


def seed_report(conn: Any, project_id: Any, run_id: Any, payload: dict[str, Any]) -> str:
    """Insert a stored report the way the publish step does: canonical JSON body and its real sha256."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(body.encode()).hexdigest()
    generated = payload.get("generated_at")
    report_date = datetime.fromisoformat(str(generated)).date() if generated else date.today()
    ordinal = conn.execute(text("SELECT coalesce(max(ordinal), 0) + 1 FROM reports WHERE project_id=:p"),
                           {"p": project_id}).scalar_one()
    conn.execute(text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,"
                      "report_date,ordinal) VALUES (:p,:r,1,:d,:ref,:rd,:o)"),
                 {"p": project_id, "r": run_id, "d": digest, "ref": "inline:" + body,
                  "rd": report_date, "o": ordinal})
    return digest


def scope_labels(payload: dict[str, Any]) -> dict[str, str]:
    """Each scope's generated id, named by the position the body lists that scope in.

    A scope id is a per-run value: each run inserts its own scope row, so two runs of one snapshot name different rows
    by construction. The sections that repeat the id - ``scope_rollup``, ``scope_comparison`` and ``observed`` - would
    therefore differ between two runs for no reason but the row's name. Replacing the value with its position keeps
    what the parity tests are for: two scopes still have to be listed as two, in the same order, with the same count
    each, so a body that dropped a scope or moved a count from one scope to another still fails.
    """
    ids = [str(s["scope_id"]) for s in payload.get("scopes") or []
           if isinstance(s, dict) and s.get("scope_id") is not None]
    return {scope_id: f"<scope {n}>" for n, scope_id in enumerate(ids, start=1)}


def relabel_ids(value: Any, labels: dict[str, str]) -> Any:
    """The same document with every string that is one of the labels' keys replaced by its label, at any depth."""
    if isinstance(value, dict):
        return {k: relabel_ids(v, labels) for k, v in value.items()}
    if isinstance(value, list):
        return [relabel_ids(v, labels) for v in value]
    if isinstance(value, str):
        return labels.get(value, value)
    return value


def gateway_response(*, code: str | None = None, outage: bool = False) -> Any:
    """One answer from the model layer, completed or failed, with the fixed words the gateway would use.

    It lived in ``test_d6_recovery.py`` until phase 4 deleted the model-unit tests; the outage test in
    ``test_r15_closeout.py`` needs it and it has nothing to do with a unit, so it is here.
    """
    from tracex.agents.models.outage import fallback
    from tracex.core.model_contracts import (
        GATEWAY_ERROR_MESSAGES,
        GatewayError,
        GenerationResponse,
        Usage,
    )

    if code is None:
        return GenerationResponse(provider="fake", model="m1", content="bounded judgment",
                                  usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15),
                                  status="completed", duration_seconds=0.2, model_calls=1, charged_tokens=15)
    message, retryable = GATEWAY_ERROR_MESSAGES[code]
    fb = fallback(code, model_calls=3, charged_tokens=6048) if outage else None
    return GenerationResponse(provider="fake", model="m1", status="error", duration_seconds=1.5,
                              error=GatewayError(code=code, message=message, retryable=retryable),
                              model_calls=3, charged_tokens=6048, fallback=fb)


def stub_side(monkeypatch, **overrides):
    """The agent side a test runs with: the real one, with the named calls replaced.

    The engine reaches the agent side through ``tracex.seam`` and names no agent module, so a test that used to patch
    ``build_context`` or ``plan_tasks`` on the stage module patches the side the stage resolves instead. The keywords
    are the five fields of :class:`tracex.seam.AgentSide`, and an attempt that carries no side of its own uses the one
    installed here for the length of the test.
    """
    from dataclasses import replace

    from tracex import seam
    from tracex.bootstrap.agent_side import build_agent_side

    current = seam._default_side or build_agent_side()
    side = replace(current, **overrides)
    monkeypatch.setattr("tracex.seam._default_side", side)
    return side
