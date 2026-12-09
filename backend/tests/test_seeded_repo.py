"""The engine run over the generated seeded repository, at the close of each scope phase.

The fixture suite proves one capability at a time on a tree built for it. This proves the engine on a tree built to be a
project: several problems at once, files that look like them and are not, and the manifests every dependency check reads.
It runs the real pipeline - ZIP, sandbox, evidence, findings, coverage, report - over the tree `tests/seeded_repo.py`
builds from `catalog/seeded/manifest.json`, and it reads that manifest to know what has to happen:

* every problem row in scope is found, by the capability the row names, with a locator inside the row's lines;
* no clean row is flagged by anything, because a finding on the control is the same failure as a missed problem.

A phase is run only once it has rows of its own, and the phase-0 run is the one that earns the rungs the catalogue
already claims: a record above `implemented` needs its id in `tests/catalog_evidence.py`'s `SEEDED_RUN_PROVEN` for a
phase whose run found it, which is what stops a promotion being typed instead of run.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config, run_attempt
from tests.helpers import make_world
from tests.seeded_repo import archive, build, load, rows_for
from tests.test_fixture_suite import HAVE_TOOLS, tool_reason

from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

pytestmark = pytest.mark.skipif(not HAVE_TOOLS, reason=tool_reason("semgrep", bubblewrap=True))

MANIFEST = load()
#: The phases with rows of their own. A phase the catalogue has not grown into yet is not a run with nothing to prove.
PHASES = [phase for phase in MANIFEST["phases"] if any(row["phase"] == phase for row in MANIFEST["files"])]


def _run(db_url, workdir, data: bytes):
    command.upgrade(alembic_config(db_url), "head")
    eng = create_engine(db_url)
    world = make_world(eng, with_job=True)
    store = LocalObjectStore(Path(workdir) / "obj")
    key = f"projects/{world['project_id']}/artifacts/a.zip"
    stored = store.put(key, data)
    with eng.begin() as c:
        artifact = c.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','seeded') RETURNING id"),
            {"p": world["project_id"], "a": world["asset_id"]}).scalar_one()
        c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:k,:v,:d,:s)"),
            {"p": world["project_id"], "a": artifact, "k": key, "v": stored.version, "d": stored.digest,
             "s": stored.size})
        job = leases.claim_next(c, "w1", datetime(2026, 1, 1, tzinfo=UTC), 60)
    state = process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        # Scoped to this run's project: the reports table is shared by every project in the database, so an unscoped
        # read finds the previous phase's report too as soon as a second phase runs in the same session.
        payload_ref = c.execute(text("SELECT payload_ref FROM reports WHERE project_id = :p"),
                                {"p": world["project_id"]}).scalar_one()
        payload = json.loads(payload_ref[len("inline:"):])
    eng.dispose()
    return state, payload


@pytest.mark.parametrize("phase", PHASES)
def test_the_engine_finds_every_seeded_problem_and_flags_no_control(pg_admin_url, tmp_path, phase):
    target = build(MANIFEST, phase, tmp_path / "repo")
    state, payload = _run(pg_admin_url, tmp_path, archive(target))
    assert state != "failed", payload.get("limitations")

    findings = payload["findings"]
    rows = rows_for(MANIFEST, phase)
    problems = [row for row in rows if row["kind"] == "problem"]
    controls = [row for row in rows if row["kind"] == "clean"]
    assert problems, f"{phase} seeds no problem, so this run proves nothing"

    missed, misplaced = [], []
    for row in problems:
        mine = [f for f in findings if f["weakness_id"] == row["weakness_id"] and f["locator"]["path"] == row["path"]]
        if not mine:
            missed.append(f"{row['path']} ({row['capability_id']})")
            continue
        # A line-located finding has to sit inside the row's lines. A dependency finding is located by lockfile, package
        # and version, and its line is the pin's, so the same span rule applies where the tool reports one.
        inside = [f for f in mine
                  if "start_line" not in f["locator"]
                  or row["start_line"] <= int(f["locator"]["start_line"]) <= row["end_line"]]
        if not inside:
            misplaced.append(f"{row['path']} ({row['capability_id']}): "
                             + repr([f["locator"] for f in mine]))
    assert not missed, "seeded problems the engine did not find:\n" + "\n".join(f"  {m}" for m in missed)
    assert not misplaced, "seeded problems found outside the lines the manifest seeds them on:\n" + "\n".join(misplaced)

    flagged = [(f["weakness_id"], f["locator"]["path"]) for f in findings
               if f["locator"]["path"] in {row["path"] for row in controls}]
    assert not flagged, f"control files a check flagged: {flagged}"
