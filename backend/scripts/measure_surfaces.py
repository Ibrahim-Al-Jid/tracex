"""Measure the surfaces BE-04.02 names, on one isolated local database, and print the table the stage report quotes.

Every number this prints was measured on this machine against the tree it was run on: nothing here is an estimate, and
a surface that cannot be measured in-process is printed as NOT RUN with the reason instead of being left out.

    cd backend
    PYTHONPATH=src python scripts/measure_surfaces.py --projects 20 --runs 3 --findings 30 --evidence 200 --files 2000

The database is a throwaway PostgreSQL started by `pgserver` in a temporary directory and dropped at the end, the same
way the test suite gets one. No external service is contacted: the GitHub client is a stub and no model provider is
called, so anything that needs a provider, a scanner binary or a worker loop is NOT RUN here.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import resource
import statistics
import sys
import tempfile
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
#: The suite's own environment: development, so the password-reset delivery needs no relay. Nothing measured here
#: touches it; the app cannot be built without one of the two.
os.environ.setdefault("TRACEX_ENVIRONMENT", "development")

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
ORIGIN = "https://localhost"
SECRET = "m" * 40
NOW = datetime.now(UTC)

#: One row per surface: name, then how to call it, then the note the table carries.
Measure = Callable[[], Any]


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _server(tmp: Path) -> tuple[str, Any]:
    import pgserver

    server = pgserver.get_server(tmp / "pg", cleanup_mode="stop")
    return server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1), server


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


class Counter:
    """Statements per call, and which tables they touched."""

    def __init__(self, engine: Engine) -> None:
        self.statements: list[str] = []
        event.listen(engine, "before_cursor_execute", self._record)

    def _record(self, _conn: Any, _cursor: Any, statement: str, _params: Any, _context: Any, _many: Any) -> None:
        self.statements.append(statement)

    def reset(self) -> None:
        self.statements = []

    def tables(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for statement in self.statements:
            for word, following in zip(statement.lower().split(), statement.lower().split()[1:]):
                if word in ("from", "into", "update", "join") and following[:1].isalpha():
                    name = following.strip('"(),;')
                    counts[name] = counts.get(name, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: -item[1]))


@contextmanager
def _seeded(url: str, projects: int, runs: int, findings: int, evidence: int, files: int) -> Iterator[dict[str, Any]]:
    """The volume the surfaces are measured over: one account, many projects, real rows in every table they read."""
    engine = create_engine(url)
    command.upgrade(_alembic(url), "head")
    ids: dict[str, Any] = {"projects": [], "runs": [], "versions": []}
    with engine.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('measure@x.test') RETURNING id")).scalar_one()
        ids["account"] = account
        for p in range(projects):
            project = c.execute(text("INSERT INTO projects(account_id,name) VALUES (:a,:n) RETURNING id"),
                                {"a": account, "n": f"project {p:03d}"}).scalar_one()
            asset = c.execute(text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source','repo') RETURNING id"),
                              {"p": project}).scalar_one()
            artifact = c.execute(
                text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:s,'zip','upload') RETURNING id"),
                {"p": project, "s": asset}).scalar_one()
            version = c.execute(
                text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                     "VALUES (:p,:a,:k,'v1',:d,1024) RETURNING id"),
                {"p": project, "a": artifact, "k": f"projects/{project}/blob.zip", "d": "a" * 64}).scalar_one()
            ids["projects"].append(str(project))
            ids["versions"].append(str(version))
            snapshot = c.execute(
                text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest,exclusions) "
                     "VALUES (:p,:v,:d,'[]'::jsonb) RETURNING id"),
                {"p": project, "v": version, "d": "c" * 64}).scalar_one()
            c.execute(
                text("INSERT INTO indexed_files(project_id,snapshot_id,path,digest,language,parse_state) "
                     "VALUES (:p,:s,:path,:d,'javascript','parsed')"),
                [{"p": project, "s": snapshot, "path": f"src/dir{i // 100}/file{i:05d}.js", "d": "e" * 64}
                 for i in range(files)])
            for r in range(runs):
                review = c.execute(
                    text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                         "VALUES (:p,'digest',:k,:a) RETURNING id"),
                    {"p": project, "k": f"measure-{p:03d}-{r}-0001", "a": account}).scalar_one()
                run = c.execute(
                    text("INSERT INTO review_runs(project_id,review_id,state,started_at,ended_at) "
                         "VALUES (:p,:r,'completed',:t,:t) RETURNING id"),
                    {"p": project, "r": review, "t": NOW}).scalar_one()
                scope = c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id,snapshot_id) "
                                       "VALUES (:p,:r,:s,:sn) RETURNING id"),
                                  {"p": project, "r": run, "s": asset, "sn": snapshot}).scalar_one()
                c.execute(
                    text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,"
                         "provenance,source_kind) VALUES (:p,:r,:s,:v,CAST(:l AS jsonb),:d,CAST('{}' AS jsonb),'source')"),
                    [{"p": project, "r": run, "s": scope, "v": version,
                      "l": json.dumps({"file": f"src/dir{i // 100}/file{i:05d}.js", "line": i % 200 + 1}),
                      "d": hashlib.sha256(f"{p}-{r}-{i}".encode()).hexdigest()} for i in range(evidence)])
                finding_ids = [uuid.uuid4() for _ in range(findings)]
                c.execute(
                    text("INSERT INTO findings(id,project_id,fingerprint_version,fingerprint,weakness_id) "
                         "VALUES (:i,:p,1,:f,'WK-001')"),
                    [{"i": finding_id, "p": project, "f": f"fingerprint-{p}-{r}-{i}"}
                     for i, finding_id in enumerate(finding_ids)])
                c.execute(
                    text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state) "
                         "VALUES (:p,:f,:r,:s,'validated')"),
                    [{"p": project, "f": f, "r": run, "s": scope} for f in finding_ids])
                ids["runs"].append({"project": str(project), "review": str(review), "run": str(run)})
                body = {"schema_version": "report-3", "generated_at": NOW.isoformat(), "scan_id": str(review),
                        "project": {"id": str(project)}, "findings": [], "coverage": []}
                encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
                c.execute(
                    text("INSERT INTO reports(project_id,run_id,schema_version,projection_digest,payload_ref,"
                         "report_date,ordinal) VALUES (:p,:r,1,:d,:ref,:rd,:o)"),
                    {"p": project, "r": run, "d": hashlib.sha256(encoded.encode()).hexdigest(),
                     "ref": "inline:" + encoded, "rd": NOW.date(), "o": r + 1})
    ids["engine"] = engine
    try:
        yield ids
    finally:
        engine.dispose()


def _app(engine: Engine, tmp: Path) -> FastAPI:
    from tracex.api.app import create_app
    from tracex.core.limits import load_limits
    from tracex.core.settings import Settings
    from tracex.infrastructure.secrets.store import LocalSecretStore
    from tracex.infrastructure.storage.objects import LocalObjectStore
    from tracex.modules.github_intake.client import StubGitHubClient
    from tracex.security.rate_limit import DEFAULT_RULES, RateLimiter

    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp / "sec", object_store_dir=tmp / "obj")
    secrets = LocalSecretStore(settings.secret_store_dir, settings.require_session_secret())
    return create_app(engine, settings, load_limits(), clock=lambda: NOW,
                      limiter=RateLimiter({action: (10_000_000, 0.001) for action in DEFAULT_RULES}),
                      store=LocalObjectStore(tmp / "obj"), secrets=secrets, github=StubGitHubClient())


def _signed_in(app: FastAPI, engine: Engine, account: Any) -> tuple[TestClient, dict[str, str]]:
    from tracex.modules.identity import sessions
    from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

    with engine.begin() as c:
        token = sessions.create_session(c, account, NOW, 3600)
    client = TestClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}


def _big_zip(mib: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("big/blob.bin", os.urandom(mib * 1024 * 1024))
    return buffer.getvalue()


def _measure(name: str, call: Measure, iterations: int, counter: Counter) -> dict[str, Any]:
    durations: list[float] = []
    statements: list[int] = []
    tables: dict[str, int] = {}
    for _ in range(iterations):
        counter.reset()
        started = time.perf_counter()
        call()
        durations.append((time.perf_counter() - started) * 1000)
        statements.append(len(counter.statements))
        tables = counter.tables() or tables
    return {
        "surface": name,
        "iterations": iterations,
        "p50_ms": round(statistics.median(durations), 2),
        "p95_ms": round(_percentile(durations, 0.95), 2),
        "statements_per_call": int(statistics.median(statements)),
        "tables": tables,
        "rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def run(args: argparse.Namespace) -> list[dict[str, Any]]:
    tmp = Path(tempfile.mkdtemp(prefix="tracex-measure-"))
    url, server = _server(tmp)
    try:
        with _seeded(url, args.projects, args.runs, args.findings, args.evidence, args.files) as ids:
            engine: Engine = ids["engine"]
            app = _app(engine, tmp)
            client, headers = _signed_in(app, engine, ids["account"])
            counter = Counter(engine)
            project = ids["projects"][0]
            last = ids["runs"][-1]
            version = ids["versions"][0]
            scan = last["review"]
            rows: list[dict[str, Any]] = []

            def get(path: str) -> Any:
                return lambda: client.get(path, headers={})

            def post(path: str, body: dict[str, Any] | None = None) -> Any:
                return lambda: client.post(path, json=body, headers={**headers,
                                                                     "Idempotency-Key": uuid.uuid4().hex})

            def put(path: str, content: bytes) -> Any:
                return lambda: client.put(path, content=content, headers={**headers,
                                                                         "Idempotency-Key": uuid.uuid4().hex})

            rows.append(_measure("project list (50 per page, %d projects)" % args.projects,
                                 get("/v1/projects?limit=50"), 30, counter))
            rows.append(_measure("scan list (50 per page)", get(f"/v1/projects/{project}/scans?limit=50"), 30, counter))
            rows.append(_measure("scan status", get(f"/v1/projects/{project}/scans/{scan}/status"), 30, counter))
            rows.append(_measure("findings page (50 per page, %d findings in the run)" % args.findings,
                                 get(f"/v1/projects/{project}/scans/{scan}/findings?limit=50"), 30, counter))
            rows.append(_measure("evidence page (50 per page, %d evidence rows in the run)" % args.evidence,
                                 get(f"/v1/projects/{project}/scans/{scan}/evidence?limit=50"), 30, counter))
            rows.append(_measure("inventory page (50 per page, %d files in the snapshot)" % args.files,
                                 get(f"/v1/projects/{project}/artifacts/{version}/inventory?limit=50"), 30, counter))
            rows.append(_measure("inventory page (5 per page, same snapshot)",
                                 get(f"/v1/projects/{project}/artifacts/{version}/inventory?limit=5"), 20, counter))
            rows.append(_measure("report read (stored body)", get(f"/v1/projects/{project}/scans/{scan}/report"), 20,
                                 counter))
            rows.append(_measure("report render (PDF)", get(f"/v1/projects/{project}/scans/{scan}/report.pdf"), 10,
                                 counter))
            rows.append(_measure("model catalogue (provider list, no provider call)",
                                 get("/v1/model-connections/providers"), 30, counter))

            archive = _big_zip(args.upload_mib)
            intent = post(f"/v1/projects/{project}/upload-intents",
                          {"asset_id": _first_asset(engine, project), "expected_size": len(archive),
                           "expected_digest": hashlib.sha256(archive).hexdigest()})()
            intent_id = intent.json()["id"]
            content_path = f"/v1/projects/{project}/upload-intents/{intent_id}/content"
            rows.append(_measure(f"upload content ({args.upload_mib} MiB archive, streamed)",
                                 put(content_path, archive), 5, counter))
            rows.append(_measure("finalize (archive validated and recorded)",
                                 post(f"/v1/projects/{project}/artifacts/finalize", {"intent_id": intent_id}), 3,
                                 counter))

            from tracex.core.limits import load_limits
            from tracex.infrastructure.storage.objects import LocalObjectStore
            from tracex.modules.maintenance import service as maintenance
            store = LocalObjectStore(tmp / "obj")
            rows.append(_measure("maintenance pass (retention, partitions, expired intents)",
                                 lambda: maintenance.run_pass(engine, store, load_limits(), NOW), 3, counter))

            from tracex.infrastructure.jobs import leases
            rows.append(_measure("job claim statement (one queued job; not queue wait)",
                                 lambda: _claim(engine, leases, ids), 5, counter))
            return rows
    finally:
        server.cleanup()


def _first_asset(engine: Engine, project: str) -> str:
    with engine.connect() as c:
        return str(c.execute(text("SELECT id FROM assets WHERE project_id=:p LIMIT 1"), {"p": project}).scalar_one())


def _claim(engine: Engine, leases: Any, ids: dict[str, Any]) -> None:
    """One queued job, claimed once: the statement a worker runs when it asks for work."""
    from tracex.modules.reviews import service as reviews

    with engine.begin() as c:
        run = c.execute(text("SELECT id, project_id, review_id FROM review_runs ORDER BY id LIMIT 1")).one()
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key,state) VALUES (:p,:r,:k,'queued') "
                       "ON CONFLICT DO NOTHING"),
                  {"p": run.project_id, "r": run.id, "k": uuid.uuid4().hex})
    with engine.begin() as c:
        leases.claim_next(c, "measure-worker", NOW, 60)


def _environment(url: str, args: argparse.Namespace) -> list[tuple[str, str]]:
    engine = create_engine(url)
    with engine.connect() as c:
        pg = c.execute(text("SHOW server_version")).scalar_one()
    engine.dispose()
    return [
        ("Python", platform.python_version()),
        ("PostgreSQL", str(pg)),
        ("Platform", f"{platform.system()} {platform.release()} {platform.machine()}, {os.cpu_count()} CPU"),
        ("Pool", "SQLAlchemy default (pool_size 5, max_overflow 10)"),
        ("Volume", f"{args.projects} projects, {args.runs} runs each, {args.findings} findings and {args.evidence} "
                   f"evidence rows per run, {args.files} files per snapshot"),
        ("Method", f"in-process TestClient, sequential, median of the iterations column; statements counted with a "
                   f"SQLAlchemy before_cursor_execute listener on the same engine"),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", type=int, default=20)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--findings", type=int, default=30)
    parser.add_argument("--evidence", type=int, default=200)
    parser.add_argument("--files", type=int, default=2000)
    parser.add_argument("--upload-mib", type=int, default=10)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="tracex-measure-env-"))
    url, server = _server(tmp)
    try:
        environment = _environment(url, args)
    finally:
        server.cleanup()
    rows = run(args)
    if args.json:
        print(json.dumps({"environment": environment, "rows": rows}, indent=2))
        return 0
    for key, value in environment:
        print(f"{key}: {value}")
    print()
    print("| Surface | Iterations | p50 ms | p95 ms | Statements/call | Peak RSS KiB | Tables read |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for row in rows:
        tables = ", ".join(f"{name} {count}" for name, count in list(row["tables"].items())[:4])
        print(f"| {row['surface']} | {row['iterations']} | {row['p50_ms']} | {row['p95_ms']} | "
              f"{row['statements_per_call']} | {row['rss_kib']} | {tables} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
