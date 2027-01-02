"""The per-project cache of static-analysis tool results (R1.7, F3, ADR-037)."""
from __future__ import annotations

import copy
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from tests.conftest import run_attempt
from tests.helpers import make_world
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.test_static_parallel_parity import _shape
from tests.tool_requirements import tool_reason

from helpers import pin_scope
from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch import cache
from tracex.deterministic.dispatch.runner import ToolResult
from tracex.engine.run import Attempt, process_job
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability import stats
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.projects.purge import purge_project
from tracex.modules.reviews.stages import REPORT

NOW = datetime(2026, 1, 1, tzinfo=UTC)
PROJECT = uuid.UUID("11111111-1111-1111-1111-111111111111")
DIGEST = "a" * 64


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    """A repository stand-in holding only what the key reads, so a test can change one input at a time."""
    real = repo_root()
    root = tmp_path / "repo"
    (root / "catalog" / "advisories" / "osv-snapshot").mkdir(parents=True)
    (root / "catalog" / "advisories" / "osv-snapshot" / "SNAPSHOT.json").write_text('{"records":["GHSA-1"]}')
    (root / "catalog" / "advisories" / "osv-snapshot" / "all.zip").write_bytes(b"advisories-v1")
    shutil.copytree(real / "sandbox" / "profiles", root / "sandbox" / "profiles")
    (root / "sandbox" / "runner").mkdir(parents=True)
    (root / "sandbox" / "runner" / "runner.py").write_text("# runner v1\n")
    # The vocabulary the key digests, and the one input a test can edit to prove an edit misses.
    shutil.copy(real / "catalog" / "ecosystems.json", root / "catalog" / "ecosystems.json")
    shutil.copytree(real / "backend" / "src" / "tracex" / "deterministic",
                    root / "backend" / "src" / "tracex" / "deterministic", ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _key(reg, repo, tool="osv-scanner", **over):
    args = {"project_id": PROJECT, "artifact_digest": DIGEST, "limits": load_limits(), "targets": None, "repo": repo}
    args.update(over)
    doc = cache.inputs(reg, tool, **args)
    assert doc is not None
    return cache.key_digest(doc)


def test_the_key_is_stable_and_ignores_limits_that_do_not_touch_a_tool(fake_repo):
    reg = load_registry()
    base = _key(reg, fake_repo)
    assert _key(reg, fake_repo) == base
    assert _key(reg, fake_repo, limits=load_limits().model_copy(update={"page_size_max": 7})) == base


def test_the_key_tracks_workspace_and_profile_contents(fake_repo):
    reg = load_registry()
    before = _key(reg, fake_repo)
    limits = load_limits()
    assert _key(reg, fake_repo, limits=limits.model_copy(update={
        "analyzer_scratch_bytes": limits.analyzer_scratch_bytes - 1,
    })) != before
    profile = fake_repo / "sandbox" / "profiles" / f"{reg.tools['osv-scanner']['profile']}.json"
    profile.write_bytes(profile.read_bytes() + b"\n")
    assert _key(reg, fake_repo) != before
    profile.unlink()
    assert cache.inputs(reg, "osv-scanner", project_id=PROJECT, artifact_digest=DIGEST, limits=limits,
                        targets=None, repo=fake_repo) is None


def test_a_changed_rule_digest_misses(fake_repo):
    reg = load_registry()
    base = _key(reg, fake_repo, tool="semgrep")
    changed = copy.deepcopy(reg)
    check = "CAP-WK-001-express-session"
    rule = next(iter(changed.capabilities[check]["rules"]))
    changed.capabilities[check]["rules"][rule] = "f" * 64
    assert _key(changed, fake_repo, tool="semgrep") != base


def test_editing_one_rule_misses_only_the_runs_that_include_its_check(fake_repo):
    reg = load_registry()
    changed = copy.deepcopy(reg)
    check = "CAP-WK-001-express-session"
    rule = next(iter(changed.capabilities[check]["rules"]))
    changed.capabilities[check]["rules"][rule] = "f" * 64
    without = [cid for cid in sorted(changed.capabilities) if cid != check
               and changed.capabilities[cid]["tool_id"] == "semgrep"]
    # the same edit, but in a run whose plan does not include that check: the key is the one it was
    assert _key(changed, fake_repo, tool="semgrep", checks=without) == _key(reg, fake_repo, tool="semgrep", checks=without)


def test_a_changed_vocabulary_misses(fake_repo: Path) -> None:
    """The lockfile names and formats decide which files a run reads, so an edit to them cannot reuse a result."""
    reg = load_registry()
    before = _key(reg, fake_repo)
    path = fake_repo / "catalog" / "ecosystems.json"
    path.write_text(path.read_text().replace('"id": "pypi"', '"id": "pypi", "note": "edited"'))
    assert _key(reg, fake_repo) != before


def test_a_changed_advisory_snapshot_misses(fake_repo):
    reg = load_registry()
    base = _key(reg, fake_repo)
    snap = fake_repo / "catalog" / "advisories" / "osv-snapshot"
    (snap / "SNAPSHOT.json").write_text('{"records":["GHSA-1","GHSA-2"]}')
    after_manifest = _key(reg, fake_repo)
    assert after_manifest != base
    (snap / "all.zip").write_bytes(b"advisories-v2")  # the data itself changed, the manifest did not
    assert _key(reg, fake_repo) not in {base, after_manifest}


@pytest.mark.parametrize("what", ["artifact", "project", "limits", "targets", "tool_version", "binary_digest", "argv",
                                   "runner", "dispatcher", "normalizer"])
def test_every_other_input_that_changes_a_result_misses(fake_repo, what):
    reg = load_registry()
    base = _key(reg, fake_repo, tool="semgrep")
    over: dict = {}
    r = reg
    if what == "artifact":
        over["artifact_digest"] = "b" * 64
    elif what == "project":
        over["project_id"] = uuid.uuid4()
    elif what == "limits":
        over["limits"] = load_limits().model_copy(update={"analyzer_timeout_seconds": load_limits().analyzer_timeout_seconds + 1})
    elif what == "targets":
        over["targets"] = ["a.js"]
    elif what == "tool_version":
        r = copy.deepcopy(reg)
        r.tools["semgrep"]["version"] = "0.0.0"
    elif what == "binary_digest":
        # The binary the record pins, rebuilt at the same version: the version alone would call it the same tool, and a
        # hit would come back from a tool that no longer exists. The record carries the digest, so the record's digest
        # in the key carries it too (ADR-038, "What the key does not hash").
        r = copy.deepcopy(reg)
        r.tools["semgrep"]["binary"] = {**r.tools["semgrep"]["binary"], "sha256": "0" * 64}
    elif what == "argv":
        r = copy.deepcopy(reg)
        r.tools["semgrep"]["argv"] = [*r.tools["semgrep"]["argv"], "--extra"]
    elif what == "runner":
        (fake_repo / "sandbox" / "runner" / "runner.py").write_text("# runner v2\n")
    elif what == "dispatcher":
        (fake_repo / "backend" / "src" / "tracex" / "deterministic" / "dispatch" / "runner.py").write_text("# changed\n")
    elif what == "normalizer":
        (fake_repo / "backend" / "src" / "tracex" / "deterministic" / "dispatch" / "normalizers" / "semgrep.py").write_text("# changed\n")
    assert _key(r, fake_repo, tool="semgrep", **over) != base


def test_target_order_does_not_matter_but_the_set_does(fake_repo):
    reg = load_registry()
    assert _key(reg, fake_repo, tool="semgrep", targets=["b.js", "a.js"]) == _key(reg, fake_repo, tool="semgrep", targets=["a.js", "b.js"])
    assert _key(reg, fake_repo, tool="semgrep", targets=["a.js"]) != _key(reg, fake_repo, tool="semgrep", targets=["a.js", "b.js"])


def test_a_key_that_cannot_be_established_means_no_caching(fake_repo):
    reg = load_registry()
    shutil.rmtree(fake_repo / "catalog")
    assert cache.inputs(reg, "osv-scanner", project_id=PROJECT, artifact_digest=DIGEST, limits=load_limits(),
                             targets=None, repo=fake_repo) is None
    assert cache.inputs(reg, "no-such-tool", project_id=PROJECT, artifact_digest=DIGEST, limits=load_limits(),
                             targets=None, repo=fake_repo) is None


def _result(status="ok"):
    return ToolResult("semgrep", "1.2.3", status, 120, 90, 456,
                      [{"rule_id": "r", "locator": {"path": "a.js", "start_line": 1}, "payload": {"k": "v"}}], ["a.js"])


@pytest.fixture
def world(fresh_db_url, tmp_path):
    from alembic import command
    from tests.conftest import alembic_config
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng)
    yield eng, w, LocalObjectStore(tmp_path / "obj"), cache.inputs(
        load_registry(), "semgrep", project_id=w["project_id"], artifact_digest=DIGEST, limits=load_limits(), targets=["a.js"])
    eng.dispose()


def test_a_stored_result_comes_back_equal_and_only_for_the_same_inputs(world):
    eng, w, store, doc = world
    assert cache.lookup(eng, store, w["project_id"], doc, NOW) is None
    assert cache.store_result(eng, store, w["project_id"], doc, _result(), NOW)
    assert cache.lookup(eng, store, w["project_id"], doc, NOW) == _result()
    assert cache.lookup(eng, store, w["project_id"], {**doc, "artifact_digest": "c" * 64}, NOW) is None
    with eng.connect() as c:
        row = c.execute(text("SELECT output_ref, versions FROM cache_entries")).one()
    assert row.output_ref.startswith(f"projects/{w['project_id']}/") and row.versions["tool_id"] == "semgrep"
    assert "source" not in str(row.versions)  # inputs and digests only


def test_a_second_store_queues_the_version_it_replaced(world):
    """The old bytes are no longer referenced by the row, so the write that replaces them has to say so."""
    eng, w, store, doc = world
    pid = w["project_id"]
    assert cache.store_result(eng, store, pid, doc, _result(), NOW)
    with eng.connect() as c:
        first = c.execute(text("SELECT output_ref, versions->>'object_version' AS v FROM cache_entries")).one()
    assert cache.store_result(eng, store, pid, doc, _result(), NOW)
    with eng.connect() as c:
        queued = c.execute(text("SELECT object_ref FROM pending_object_deletions WHERE project_id=:p"),
                           {"p": pid}).scalars().all()
    assert f"{first.output_ref}@{first.v}" in queued


def test_only_an_ok_result_is_stored(world):
    eng, w, store, doc = world
    assert not cache.store_result(eng, store, w["project_id"], doc, _result("no_targets"), NOW)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM cache_entries")).scalar_one() == 0


def test_an_expired_entry_is_a_miss_and_is_replaced_and_then_swept(world):
    eng, w, store, doc = world
    cache.store_result(eng, store, w["project_id"], doc, _result(), NOW)
    late = NOW + timedelta(seconds=cache.TTL_SECONDS + 1)
    assert cache.lookup(eng, store, w["project_id"], doc, late) is None
    assert cache.sweep_expired(eng, store, late) == 1
    assert store.list_keys(f"projects/{w['project_id']}") == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM cache_entries")).scalar_one() == 0


def test_a_refill_after_expiry_survives_cleanup_of_the_old_version(world, monkeypatch):
    eng, w, store, doc = world
    pid = w["project_id"]
    cache.store_result(eng, store, pid, doc, _result(), NOW)
    late = NOW + timedelta(seconds=cache.TTL_SECONDS + 1)
    remove = store.delete_version

    def refill(key, version):
        # The SQL expiry committed. A new scan writes the same logical key before the old delete is acknowledged.
        assert cache.store_result(eng, store, pid, doc, _result(), late)
        remove(key, version)

    monkeypatch.setattr(store, "delete_version", refill)
    assert cache.sweep_expired(eng, store, late) == 1
    assert cache.lookup(eng, store, pid, doc, late) == _result()


def test_the_maintenance_pass_sweeps_expired_entries(world):
    from tracex.modules.maintenance.service import run_pass

    eng, w, store, doc = world
    cache.store_result(eng, store, w["project_id"], doc, _result(), NOW)
    assert run_pass(eng, store, load_limits(), NOW).cache_entries == 0
    late = NOW + timedelta(seconds=cache.TTL_SECONDS + 1)
    assert run_pass(eng, store, load_limits(), late).cache_entries == 1
    assert run_pass(eng, store, load_limits(), late).cache_entries == 0


def test_a_stored_object_that_was_altered_is_a_miss(world):
    eng, w, store, doc = world
    cache.store_result(eng, store, w["project_id"], doc, _result(), NOW)
    with eng.connect() as c:
        ref = c.execute(text("SELECT output_ref FROM cache_entries")).scalar_one()
    store.put(ref, b'{"tool_id":"semgrep"}')  # a new version under the same key, not the one the entry names
    with eng.begin() as c:
        c.execute(text("UPDATE cache_entries SET versions = jsonb_set(versions, '{object_sha256}', '\"00\"')"))
    assert cache.lookup(eng, store, w["project_id"], doc, NOW) is None


def test_the_entry_and_its_bytes_go_with_the_project(world):
    eng, w, store, doc = world
    cache.store_result(eng, store, w["project_id"], doc, _result(), NOW)
    with eng.begin() as c:
        c.execute(text("UPDATE projects SET state='deleting', updated_at=:t WHERE id=:p"), {"t": NOW, "p": w["project_id"]})
    assert purge_project(eng, store, w["project_id"], NOW + timedelta(hours=49), grace_seconds=48 * 3600) is not None
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM cache_entries")).scalar_one() == 0
    assert store.list_keys(f"projects/{w['project_id']}") == []


def test_an_entry_cannot_be_written_for_a_project_that_no_longer_exists(world):
    eng, w, store, doc = world
    gone = uuid.uuid4()
    assert not cache.store_result(eng, store, gone, {**doc, "project_id": str(gone)}, _result(), NOW)
    assert store.list_keys(f"projects/{gone}") == []


skip_real = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                               reason=tool_reason("semgrep", bubblewrap=True))


def _second_run(eng, w, store):
    """The same bytes uploaded again, as a new artifact version, then a second review of the project."""
    with eng.begin() as c:
        old = c.execute(text("SELECT artifact_id, object_key, object_version, digest FROM artifact_versions")).one()
        key = f"projects/{w['project_id']}/artifacts/b.zip"
        stored = store.put(key, store.get(old.object_key, old.object_version))
        assert stored.digest == old.digest
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": old.artifact_id, "k": key, "v": stored.version, "d": stored.digest,
                   "s": stored.size})
        review = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                                "VALUES (:p,'d','idem-key-0002',:a) RETURNING id"),
                              {"p": w["project_id"], "a": w["account_id"]}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                        {"p": w["project_id"], "r": review}).scalar_one()
        c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a)"),
                  {"p": w["project_id"], "r": run, "a": w["asset_id"]})
        pin_scope(c, project_id=w["project_id"], run_id=run)
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,'job-key-2')"),
                  {"p": w["project_id"], "r": run})
        return leases.claim_next(c, "w2", NOW + timedelta(minutes=5), 60)


def _report(eng, run_id):
    import json
    with eng.connect() as c:
        raw = c.execute(text("SELECT payload_ref FROM reports WHERE run_id=:r"), {"r": run_id}).scalar_one()
    return json.loads(raw[len("inline:"):])


@skip_real
def test_a_second_review_of_the_same_archive_reuses_the_result_and_reports_the_same(fresh_db_url, tmp_path, monkeypatch):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    reg, limits = load_registry(), load_limits()
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=reg,
                           limits=limits,
                           tool_root=TOOL_ROOT,
                           now=NOW,
                           tool_cache=True,
                       )) == "completed"
    cold = _report(eng, job.run_id)

    def refuse(*a, **k):
        raise AssertionError("the tool ran although every input was the same")

    monkeypatch.setattr(static_stage, "run_registered_tool", refuse)
    job2 = _second_run(eng, w, store)
    assert process_job(Attempt(
                           engine=eng,
                           job=job2,
                           store=store,
                           reg=reg,
                           limits=limits,
                           tool_root=TOOL_ROOT,
                           now=NOW + timedelta(minutes=5),
                           tool_cache=True,
                       )) == "completed"
    warm = _report(eng, job2.run_id)
    assert cold["findings"]
    # What a second run legitimately changes: its ids and time, its scopes, its comparison with the first run, and each
    # finding's lifecycle (new, then persisting). Everything else, findings and coverage included, must be equal.
    drop = {"generated_at", "run_id", "scan_id", "scopes", "comparison"}

    def comparable(rep):
        kept = {k: v for k, v in rep.items() if k not in drop}
        kept["findings"] = [{k: v for k, v in f.items() if k != "lifecycle"} for f in rep["findings"]]
        return _shape(kept, {})

    assert comparable(warm) == comparable(cold)
    with eng.connect() as c:
        rows = c.execute(text("SELECT task_id, run_id FROM resource_usage")).all()
        usage = sorted((r.task_id, r.run_id == job.run_id) for r in rows)
    assert usage == [("cache_hit:gitleaks", False), ("cache_hit:semgrep", False),
                     ("cache_miss:gitleaks", True), ("cache_miss:semgrep", True),
                     ("gitleaks", True), ("semgrep", True)]
    with create_engine(fresh_db_url).connect() as c:
        report = stats.collect(c, NOW + timedelta(minutes=6), timedelta(days=1), first_result_stage=REPORT)
    assert report["cache"] == [{"tool": "gitleaks", "hits": 1, "misses": 1, "hit_rate": 0.5},
                               {"tool": "semgrep", "hits": 1, "misses": 1, "hit_rate": 0.5}]


@skip_real
def test_another_project_with_the_same_archive_does_not_reuse_it(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    reg, limits = load_registry(), load_limits()
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=reg,
                           limits=limits,
                           tool_root=TOOL_ROOT,
                           now=NOW,
                           tool_cache=True,
                       )) == "completed"
    with eng.connect() as c:
        entries = c.execute(text("SELECT versions->>'tool_id' AS tool FROM cache_entries WHERE project_id=:p ORDER BY 1"),
                            {"p": w["project_id"]}).scalars().all()
        other = c.execute(text("SELECT count(*) FROM cache_entries WHERE project_id<>:p"), {"p": w["project_id"]}).scalar_one()
    assert entries == ["gitleaks", "semgrep"]  # one entry per tool that ran, and no entry belongs to another project
    assert other == 0
    other_doc = cache.inputs(reg, "semgrep", project_id=uuid.uuid4(), artifact_digest=DIGEST, limits=limits, targets=None)
    assert other_doc is not None and cache.lookup(eng, store, uuid.uuid4(), other_doc, NOW) is None


@skip_real
def test_with_the_cache_off_nothing_is_read_or_written(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(run_attempt(eng, job, store)) == "completed"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM cache_entries")).scalar_one() == 0
        assert [r.task_id for r in c.execute(text("SELECT task_id FROM resource_usage"))] == ["gitleaks", "semgrep"]


def test_the_code_digest_covers_both_roots_and_the_packages_below_them(tmp_path: Path) -> None:
    """Both roots are code the analyzers run, so a change under either one belongs in the key that decides a cache hit.

    Asserted one root at a time, because a root that no longer exists is silently skipped by rglob: a digest that covered
    only the sandbox would pass a test that changed a sandbox file and nothing else.
    """
    from tracex.deterministic.dispatch import cache

    runner = tmp_path / "sandbox" / "runner"
    (runner / "nested").mkdir(parents=True)
    (runner / "runner.py").write_text("print('a')\n")
    (runner / "nested" / "helper.py").write_text("print('b')\n")
    dispatch = tmp_path / "backend" / "src" / "tracex" / "deterministic" / "dispatch" / "normalizers"
    dispatch.mkdir(parents=True)
    (dispatch / "semgrep.py").write_text("print('s1')\n")

    first = cache._code_digest(tmp_path)
    (runner / "nested" / "helper.py").write_text("print('c')\n")
    second = cache._code_digest(tmp_path)
    assert second != first, "a change under the sandbox root left the cache key alone"
    (dispatch / "semgrep.py").write_text("print('s2')\n")
    assert cache._code_digest(tmp_path) != second, "a change under the deterministic root left the cache key alone"
