"""Project purge job (R1.1 A3): rows, stored objects and report access all gone, with an audit entry."""
from __future__ import annotations

import hashlib
import io
import threading
import uuid
import zipfile
from datetime import timedelta

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from tests.conftest import alembic_config
from tests.helpers import KeyedClient, seed_report
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database import schema
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.modules.projects.purge import PROJECT_TABLES_IN_PURGE_ORDER, purge_due_projects, purge_project
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "p" * 40
GRACE = load_limits().project_purge_grace_seconds


def zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in files.items():
            # A fixed entry timestamp. writestr stamps the current time, so two calls a second apart
            # returned different bytes and any test that built an intent from one call and uploaded
            # another call's bytes failed on the digest.
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), body)
    return b.getvalue()


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj"),
                     load_limits(), clock=lambda: NOW, store=store)

    def login(subject: str):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            token = sessions.create_session(c, acc, NOW, 3600)
        # KeyedClient: A2 requires an Idempotency-Key on every side-effect mutation, and these tests are not about that.
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}

    yield eng, store, login
    eng.dispose()


def project_with_upload(client: KeyedClient, headers: dict[str, str], name: str) -> tuple[str, str]:
    """A project with a finalized artifact, one queued scan, and a report-shaped run."""
    pid = client.post("/v1/projects", json={"name": name}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    data = zip_bytes({"a.js": b"x=1"})
    intent = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                         json={"asset_id": aid, "expected_size": len(data),
                               "expected_digest": hashlib.sha256(data).hexdigest()}).json()
    assert client.put(intent["upload_url"], headers=headers, content=data).status_code == 204
    assert client.post(f"/v1/projects/{pid}/artifacts/finalize", headers=headers,
                       json={"intent_id": intent["id"]}).status_code == 201
    scan = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                       headers={**headers, "Idempotency-Key": "key-" + uuid.uuid4().hex[:12]})
    assert scan.status_code == 202
    return pid, scan.json()["scan_id"]


def fill_run(eng, pid: str, scan_id: str) -> None:
    """The rows a finished run leaves behind, in the shapes the pipeline and the report writer use."""
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs WHERE project_id=:p AND review_id=:s"),
                        {"p": pid, "s": scan_id}).scalar_one()
        scope = c.execute(text("SELECT id FROM run_scopes WHERE project_id=:p AND run_id=:r"), {"p": pid, "r": run}).scalar_one()
        version = c.execute(text("SELECT id FROM artifact_versions WHERE project_id=:p"), {"p": pid}).scalar_one()
        stage = c.execute(
            text("UPDATE stage_runs SET state='completed' WHERE project_id=:p AND run_id=:r AND stage_id='static_analysis' "
                 "RETURNING id"), {"p": pid, "r": run}).scalar_one()
        tool = c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                 "VALUES (:p,:r,:s,'semgrep','1.187.0',:d,'completed') RETURNING id"),
            {"p": pid, "r": run, "s": stage, "d": "c" * 64}).scalar_one()
        observation = c.execute(
            text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
                 "VALUES (:p,:r,:s,:t,'rule','r','{}','{}') RETURNING id"),
            {"p": pid, "r": run, "s": scope, "t": tool}).scalar_one()
        evidence = c.execute(
            text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,content_digest,provenance,source_kind) "
                 "VALUES (:p,:r,:s,:v,'{}',:d,'{}','source') RETURNING id"),
            {"p": pid, "r": run, "s": scope, "v": version, "d": "e" * 64}).scalar_one()
        c.execute(text("INSERT INTO evidence_links(project_id,run_id,observation_id,evidence_id,relation) "
                       "VALUES (:p,:r,:o,:e,'supports')"), {"p": pid, "r": run, "o": observation, "e": evidence})
        finding = c.execute(
            text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                 "VALUES (:p,1,:f,'WK-001') RETURNING id"), {"p": pid, "f": uuid.uuid4().hex}).scalar_one()
        occurrence = c.execute(
            text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state) "
                 "VALUES (:p,:f,:r,:s,'validated') RETURNING id"), {"p": pid, "f": finding, "r": run, "s": scope}).scalar_one()
        c.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                       "VALUES (:p,:r,:o,:e,'supports')"), {"p": pid, "r": run, "o": occurrence, "e": evidence})
        c.execute(text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,priority,rationale) "
                       "VALUES (:p,:o,'foundation-0','medium','high','P2','r')"), {"p": pid, "o": occurrence})
        c.execute(text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,eligible_count,reviewed_count) "
                       "VALUES (:p,:r,:s,'CWE-614','executed',1,1)"), {"p": pid, "r": run, "s": scope})
        seed_report(c, pid, run, {"findings": [], "scan_id": scan_id})
        c.execute(text("INSERT INTO cache_entries(project_id,key_digest,output_ref,versions,expires_at) "
                       "VALUES (:p,:k,'projects/x','{}',:e)"), {"p": pid, "k": "a" * 64, "e": NOW + timedelta(days=1)})
        c.execute(text("INSERT INTO project_memory(project_id,fact_ref,provenance) VALUES (:p,'fact','{}')"), {"p": pid})


def count_rows(eng, table: str, pid: str) -> int:
    with eng.connect() as c:
        statement = text(f"SELECT count(*) FROM {table} WHERE project_id=:p")  # noqa: S608 - a test table name
        return int(c.execute(statement, {"p": pid}).scalar_one())


def test_purge_table_order_covers_every_project_scoped_table() -> None:
    scoped = {name for name, t in schema.metadata.tables.items() if "project_id" in t.c}
    # Audit and security events are kept on purpose: their project reference is cleared, not their rows.
    scoped -= {"audit_events", "security_events"}
    assert set(PROJECT_TABLES_IN_PURGE_ORDER) == scoped
    assert len(PROJECT_TABLES_IN_PURGE_ORDER) == len(set(PROJECT_TABLES_IN_PURGE_ORDER))


def test_purge_removes_rows_objects_and_report_access(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, scan_id = project_with_upload(client, headers, "doomed")
    fill_run(eng, pid, scan_id)
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    # One active review per account (ADR-016), so the control project gets its scan after the delete.
    survivor, survivor_scan = project_with_upload(client, headers, "survivor")
    fill_run(eng, survivor, survivor_scan)
    assert store.list_keys(f"projects/{pid}") and store.list_keys(f"projects/{survivor}")
    # Access is gone at once, and queued work stops with the project.
    assert client.get(f"/v1/projects/{pid}").status_code == 404
    assert client.get(f"/v1/projects/{pid}/scans/{scan_id}/report").status_code == 404
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM jobs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='project.delete'")).scalar_one() == 1

    # Inside the grace period nothing is destroyed.
    assert purge_due_projects(eng, store, load_limits(), NOW) == []
    assert count_rows(eng, "artifact_versions", pid) == 1
    assert store.list_keys(f"projects/{pid}")

    report = purge_project(eng, store, uuid.UUID(pid), NOW + timedelta(seconds=GRACE + 1), grace_seconds=GRACE)
    assert report is not None
    assert report.rows_removed > 0 and report.objects_removed >= 1

    for table in PROJECT_TABLES_IN_PURGE_ORDER:
        assert count_rows(eng, table, pid) == 0, table
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == 0
        purge_audit = c.execute(text("SELECT project_id, target_id, outcome FROM audit_events "
                                     "WHERE event_type='project.purge'")).all()
        assert len(purge_audit) == 1
        assert purge_audit[0].project_id is None and purge_audit[0].target_id == pid and purge_audit[0].outcome == "allowed"
        # The delete-time audit entry survives the project, with its reference cleared.
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='project.delete' "
                              "AND project_id IS NULL")).scalar_one() == 1
    assert store.list_keys(f"projects/{pid}") == []
    assert client.get(f"/v1/projects/{pid}").status_code == 404
    assert client.get(f"/v1/projects/{pid}/scans/{scan_id}/report").status_code == 404
    assert client.get(f"/v1/projects/{pid}/scans/{scan_id}/export").status_code == 404

    # Idempotent: a second pass finds nothing to do, and the other project is untouched.
    assert purge_due_projects(eng, store, load_limits(), NOW + timedelta(seconds=GRACE + 1)) == []
    assert count_rows(eng, "artifact_versions", survivor) == 1
    assert store.list_keys(f"projects/{survivor}")
    assert client.get(f"/v1/projects/{survivor}").status_code == 200


def test_purge_never_touches_an_active_project(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "alive")
    later = NOW + timedelta(days=30)
    assert purge_project(eng, store, uuid.UUID(pid), later, grace_seconds=GRACE) is None
    assert count_rows(eng, "artifact_versions", pid) == 1
    assert store.list_keys(f"projects/{pid}")
    assert purge_due_projects(eng, store, load_limits(), later) == []


def test_purge_cancels_a_running_run_before_removing_it(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, scan_id = project_with_upload(client, headers, "busy")
    with eng.begin() as c:
        c.execute(text("UPDATE review_runs SET state='running', started_at=:n WHERE project_id=:p"), {"n": NOW, "p": pid})
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    with eng.connect() as c:
        row = c.execute(text("SELECT state, ended_at FROM review_runs WHERE project_id=:p"), {"p": pid}).one()
    assert row.state == "cancelled" and row.ended_at is not None
    report = purge_project(eng, store, uuid.UUID(pid), NOW + timedelta(seconds=GRACE + 1), grace_seconds=GRACE)
    assert report is not None and count_rows(eng, "review_runs", pid) == 0


def test_two_purge_workers_racing_one_project_purge_it_once(env) -> None:
    """Two passes may name the same due project. One purges it, the other finds nothing to do, and neither errors."""
    eng, store, login = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "raced")
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    later = NOW + timedelta(seconds=GRACE + 1)
    barrier = threading.Barrier(2)
    results: list[object] = []

    def worker() -> None:
        barrier.wait()
        results.append(purge_project(eng, store, uuid.UUID(pid), later, grace_seconds=GRACE))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # Both threads finished, and exactly one of them did the purge: the row lock serialises them and the loser
    # finds the project gone in its second phase.
    assert len(results) == 2
    assert len([result for result in results if result is not None]) == 1
    for table in ("artifact_versions", "upload_intents", "reports", "stage_runs", "jobs"):
        assert count_rows(eng, table, pid) == 0, table
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='project.purge'")).scalar_one() == 1
    assert store.list_keys(f"projects/{pid}") == []


def test_immutable_rows_can_only_be_deleted_by_the_purge(env) -> None:
    eng, store, login = env
    client, headers = login("a")
    pid, _ = project_with_upload(client, headers, "immutable")
    with pytest.raises(DBAPIError), eng.begin() as c:
        c.execute(text("DELETE FROM artifact_versions WHERE project_id=:p"), {"p": pid})
    # The hatch lifts the immutability trigger, not referential integrity: the run's pin names the version it analysed,
    # so the version is still refused while the pin is there. The purge removes the pin first, which is the order this
    # test now follows.
    with pytest.raises(DBAPIError), eng.begin() as c:
        c.execute(text("SELECT set_config('tracex.purge_project', :v, true)"), {"v": pid})
        c.execute(text("DELETE FROM artifact_versions WHERE project_id=:p"), {"p": pid})
    with eng.begin() as c:
        c.execute(text("SELECT set_config('tracex.purge_project', :v, true)"), {"v": pid})
        c.execute(text("DELETE FROM scope_artifacts WHERE project_id=:p"), {"p": pid})
        assert c.execute(text("DELETE FROM artifact_versions WHERE project_id=:p"), {"p": pid}).rowcount == 1
    # The escape hatch is scoped to one project: another project's rows stay immutable.
    assert client.delete(f"/v1/projects/{pid}", headers=headers).status_code == 202
    other, _ = project_with_upload(client, headers, "other")
    with pytest.raises(DBAPIError), eng.begin() as c:
        c.execute(text("SELECT set_config('tracex.purge_project', :v, true)"), {"v": pid})
        c.execute(text("DELETE FROM artifact_versions WHERE project_id=:p"), {"p": other})
