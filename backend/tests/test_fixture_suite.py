"""Fixture suite and deterministic parity (R1.2 C7, TEST-005, TEST-006).

For every registered capability the suite runs its positive fixture and its clean fixture through the real pipeline
(ZIP, sandboxed Semgrep, evidence, findings, coverage, report):
  * positive: at least one finding for the capability's weakness, with a locator inside the fixture and evidence digests
  * clean: no findings, and the run completes (an empty result is only trusted together with coverage)
  * parity: the same snapshot analysed twice, in two separate databases, gives the same report (run and finding ids
    are generated per run and are the only fields that may differ)
New capabilities are picked up automatically from the registry. When CI=true (GitHub Actions) or
TRACEX_REQUIRE_SEMGREP=1, a missing tool fails the suite instead of skipping it.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import uuid
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.catalog_evidence import PIPELINE_PROVEN
from tests.conftest import _swap_db, alembic_config, run_attempt
from tests.helpers import make_world
from tests.tool_requirements import tool_reason

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import FIXTURE_KINDS, load_registry
from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

NOW = datetime(2026, 1, 1, tzinfo=UTC)
TOOL_ROOT = Path("/tmp/sg")
HAVE_TOOLS = (TOOL_ROOT / "bin" / "semgrep").exists() and shutil.which("bwrap") is not None
# GitHub Actions sets CI=true, and the backend job installs both tools, so there a missing tool is a failure.
if (os.environ.get("TRACEX_REQUIRE_SEMGREP") == "1" or os.environ.get("CI") == "true") and not HAVE_TOOLS:
    raise RuntimeError(
        f"this run must not skip the fixture suite, but {tool_reason('semgrep', bubblewrap=True)}"
    )
pytestmark = pytest.mark.skipif(not HAVE_TOOLS, reason=tool_reason("semgrep", bubblewrap=True))

REGISTRY = load_registry()
#: The kinds the suite runs, and what each one must produce: a positive fixture must report, and every other kind here
#: must stay quiet. `fixed` and `near_miss` are the two that make a support state earned rather than typed - the repair
#: of the positive tree, and a lookalike that is not the defect - so they are run as trees the check must not fire on.
QUIET_KINDS = ("clean", "fixed", "near_miss")
RUN_KINDS = ("positive", *QUIET_KINDS)
CASES = [(cap["id"], kind, cap["fixtures"][kind]) for cap in sorted(REGISTRY.capabilities.values(), key=lambda c: c["id"])
         for kind in RUN_KINDS if kind in cap.get("fixtures", {})]


def _zip_dir(d: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        files = [f for f in sorted(d.rglob("*")) if f.is_file()]
        # A fixture folder that moved used to zip to an empty archive and the check then ran over nothing.
        assert files, f"nothing to zip under {d}"
        for f in files:
            z.write(f, f.relative_to(d).as_posix())
    return buf.getvalue()


@contextmanager
def _database(pg_admin_url: str):
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = _swap_db(pg_admin_url, name)
    try:
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def run_fixture(db_url: str, workdir: Path, fixture_rel: str) -> tuple[str, dict]:
    command.upgrade(alembic_config(db_url), "head")
    eng = create_engine(db_url)
    w = make_world(eng, with_job=True)
    data = _zip_dir(repo_root() / fixture_rel)
    store = LocalObjectStore(workdir / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, data)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        job = leases.claim_next(c, "w1", NOW, 60)
    state = process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        payload = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    eng.dispose()
    return state, payload


PER_RUN_ID = "<generated per run>"


def parity_projection(payload: dict) -> dict:
    """The report without the ids that are generated per run.

    ``artifact_version_id`` is one of them: the two runs here are two databases and two uploads, so they name different
    artifact version rows by design. ``project.id`` and ``asset.id`` are the same kind of value: each run is a new
    database with a freshly inserted project row and asset row, so the two bodies name different rows by construction.
    Those two ids are replaced with a placeholder rather than dropped, so the block still has to be there and a body
    that is missing it still fails: what is normalised is the value, not the structure. What has to match is the review
    of the files.
    """
    out = dict(payload)
    for k in ("run_id", "scan_id", "scopes", "generated_at", "artifact_version_id"):
        out.pop(k, None)
    for block in ("project", "asset"):
        if isinstance(out.get(block), dict):
            out[block] = {**out[block], "id": PER_RUN_ID}
    out["findings"] = [{k: v for k, v in f.items() if k != "finding_id"} for f in payload["findings"]]
    for f in out["findings"]:
        f.pop("occurrence_id", None)
        f["evidence"] = [{k: v for k, v in e.items() if k != "id"} for e in f["evidence"]]
    return out


def test_every_capability_has_both_fixtures():
    for cap in REGISTRY.capabilities.values():
        assert {"positive", "clean"} <= set(cap.get("fixtures", {})), f"{cap['id']} needs a positive and a clean fixture"


def test_every_capability_the_pipeline_proved_is_one_this_suite_runs():
    """The set a promotion reads is the set this suite runs, so an id added there cannot be a claim with nothing behind
    it: a capability in the set has to be in the registry with the two fixtures the run needs."""
    for cap_id in sorted(PIPELINE_PROVEN):
        assert cap_id in REGISTRY.capabilities, f"{cap_id} is listed as pipeline-proven and is not a record"
        assert {"positive", "clean"} <= set(REGISTRY.capabilities[cap_id].get("fixtures", {})), cap_id


def test_every_kind_the_suite_runs_is_a_kind_a_record_may_declare():
    """A kind this suite runs and the loader refuses is a tree nobody can ship; a kind it does not run is a tree nobody
    looked at, so the run list is held to the loader's closed vocabulary here rather than discovered at a promotion."""
    assert set(RUN_KINDS) <= set(FIXTURE_KINDS), sorted(set(RUN_KINDS) - set(FIXTURE_KINDS))


#: The one fixture whose run cannot complete, and why. A Python project whose requirements file pins no version has
#: nothing for the advisory check to resolve, osv-scanner says so by exiting 128, and the run reports that as a failed
#: check rather than a skip: a security scanner does not call an unchecked dependency scan completed. The run stays
#: partial, and the reason has to be named in the report, not just the state.
#: The capabilities this suite proves end to end: their positive fixture has to publish a `validated` finding at E3.
#: The set lives in tests/catalog_evidence.py because the promotion test reads it too: a record above `implemented` is
#: refused unless its id is here, so the proof and the claim are the same list rather than two that agree today.
E3_PROVEN = PIPELINE_PROVEN

PARTIAL_BY_DESIGN = {
    ("CAP-WK-023-pypi-non-registry-dependency", "positive"): (
        "CAP-WK-002-pypi-lockfile",
        "OSV found no package versions in the selected dependency files.",
    ),
}


@pytest.mark.parametrize(("cap_id", "kind", "fixture"), CASES, ids=[f"{c}:{k}" for c, k, _ in CASES])
def test_fixture_result_matches_its_kind(pg_admin_url, tmp_path, cap_id, kind, fixture):
    cap = REGISTRY.capabilities[cap_id]
    with _database(pg_admin_url) as url:
        state, payload = run_fixture(url, tmp_path, fixture)
    expected = "partial" if (cap_id, kind) in PARTIAL_BY_DESIGN else "completed"
    assert state == expected, payload.get("limitations")
    if expected == "partial":
        check_id, words = PARTIAL_BY_DESIGN[(cap_id, kind)]
        assert any(check_id in line and words in line for line in payload["limitations"]), payload["limitations"]
    mine = [f for f in payload["findings"] if f["weakness_id"] == cap["weakness_id"]]
    if kind == "positive":
        assert mine, f"{cap_id}: positive fixture produced no finding"
        for f in mine:
            assert len(f["evidence_digest"]) == 64
            # a dependency finding is located by lockfile, package and version; the others by line
            assert f["locator"].get("start_line", 1) >= 1 and ("start_line" in f["locator"] or f["locator"]["package"])
            assert (repo_root() / fixture / f["locator"]["path"]).is_file()
        if cap_id in E3_PROVEN:
            # A promotion claims E3, so the fixture has to prove it: a state that changed while the finding stayed at E2
            # fails here rather than in a report nobody read. The set is explicit because the state is the claim, not
            # the proof, and a capability promoted elsewhere cannot make this suite red for a reason of its own.
            assert any(f["validation_state"] == "validated" for f in mine), (
                f"{cap_id} is listed as proving E3, so its positive fixture has to publish a `validated` finding: "
                + repr([(f["weakness_id"], f["validation_state"]) for f in mine]))
    else:
        assert not mine, f"{cap_id}: {kind} fixture produced {len(mine)} finding(s)"
    assert payload["code_index"]["files"] >= 1  # an empty result always comes with an inventory


@pytest.mark.parametrize(("cap_id", "kind", "fixture"), CASES, ids=[f"{c}:{k}" for c, k, _ in CASES])
def test_same_snapshot_gives_the_same_report(pg_admin_url, tmp_path, cap_id, kind, fixture):
    results = []
    for n in range(2):
        with _database(pg_admin_url) as url:
            (tmp_path / str(n)).mkdir()
            results.append(run_fixture(url, tmp_path / str(n), fixture))
    (s1, p1), (s2, p2) = results
    assert s1 == s2
    assert parity_projection(p1) == parity_projection(p2)
    assert p1["snapshot_digest"] == p2["snapshot_digest"]
