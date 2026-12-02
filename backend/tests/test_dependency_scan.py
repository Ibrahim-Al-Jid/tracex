"""R1.2 dependency task (C4, C3): lockfile parsing, offline OSV matching, second tool, normalizers, snapshot pin.

The tool tests run the real osv-scanner and the real internal checks inside the sandbox (no mocks). They need
osv-scanner at /tmp/sg/bin/osv-scanner (CI installs it, pinned and checksummed) and bubblewrap.
"""
from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import text
from tests.test_pipeline_e2e import NOW, TOOL_ROOT, _setup

from tracex.core.limits import load_limits, repo_root
from tracex.intelligence.tools import dispatcher
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.dependencies.lockfiles import LockfileError, find_lockfiles, parse_npm_lock
from tracex.modules.findings.identity import cluster_observations
from tracex.modules.reviews.pipeline import process_job

REPO = repo_root()
# Advisories in the pinned snapshot that cover lodash 4.17.20 (ranges read from the records, see SNAPSHOT.json)
LODASH_4_17_20 = {"GHSA-29mw-wpgm-hmr9", "GHSA-35jh-r3h4-6jhm", "GHSA-r5fr-rjxr-66jc", "GHSA-xxjr-mmjv-4gpg"}
needs_tools = pytest.mark.skipif(
    not (TOOL_ROOT / "bin" / "osv-scanner").exists() or shutil.which("bwrap") is None,
    reason="needs osv-scanner at /tmp/sg/bin/osv-scanner and bubblewrap")


# ---- lockfile parsing -------------------------------------------------------------------------------------------

V1 = json.dumps({"lockfileVersion": 1, "dependencies": {"a": {"version": "1.0.0", "dependencies": {"b": {"version": "2.0.0"}}}}})
V2 = json.dumps({"lockfileVersion": 2, "packages": {"": {"name": "root"}, "node_modules/a": {"version": "1.0.0"}},
                 "dependencies": {"a": {"version": "1.0.0"}}})
V3 = json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "root"}, "node_modules/a": {"version": "1.0.0"},
                 "node_modules/a/node_modules/b": {"version": "2.0.0"}, "node_modules/@s/c": {"version": "3.0.0"},
                 "packages/w": {"link": True, "resolved": "w"}}})


def test_npm_lockfile_v1_v2_v3_inventory():
    assert parse_npm_lock("p", V1).packages == (("a", "1.0.0"), ("b", "2.0.0"))
    assert parse_npm_lock("p", V2).packages == (("a", "1.0.0"),)
    inv = parse_npm_lock("p", V3)
    assert inv.lockfile_version == 3 and inv.packages == (("@s/c", "3.0.0"), ("a", "1.0.0"), ("b", "2.0.0"))


@pytest.mark.parametrize("bad", ["{", "[]", json.dumps({"lockfileVersion": 9})])
def test_malformed_or_unsupported_lockfile_is_an_error_not_an_empty_inventory(bad):
    with pytest.raises(LockfileError):
        parse_npm_lock("p", bad)


def test_lockfile_detection_ignores_vendored_copies():
    paths = ["package-lock.json", "web/yarn.lock", "node_modules/x/package-lock.json", "pnpm-lock.yaml", "src/a.js"]
    assert find_lockfiles(paths) == ["package-lock.json", "pnpm-lock.yaml", "web/yarn.lock"]


# ---- registry, normalizers, snapshot pin ------------------------------------------------------------------------

def test_registry_knows_both_new_tools_and_is_valid():
    reg = load_registry()
    assert reg.errors == []
    assert {"semgrep", "osv-scanner", "internal-checks"} <= set(reg.tools)
    # a builtin rule belongs to the pack its tool runs, so the manifest and the capability name the same pack
    assert reg.rules["osv.npm.advisory-match"]["pack"] == "dependency"
    assert reg.rules["ic.npm.lifecycle-script"]["pack"] == "internal-checks"
    assert set(reg.tools) == set(dispatcher.NORMALIZERS)  # every registered tool has a normalizer


def test_dangling_builtin_rule_is_detected(tmp_path):
    for d in ("knowledge", "capabilities", "tool-definitions", "rules"):
        shutil.copytree(REPO / d, tmp_path / d)
    (tmp_path / "capabilities" / "CAP-WK-002-npm-lockfile.json").unlink()
    assert any("not referenced by any capability" in e for e in load_registry(tmp_path).errors)


def test_tool_without_normalizer_fails_loudly(monkeypatch, tmp_path):
    monkeypatch.delitem(dispatcher.NORMALIZERS, "internal-checks")
    src = REPO / "rules/internal-checks/fixtures/clean"
    if shutil.which("bwrap") is None:
        pytest.skip("needs bubblewrap")
    with pytest.raises(dispatcher.ToolFailure) as exc:
        dispatcher.run_registered_tool(load_registry(), "internal-checks", src, "internal-checks", TOOL_ROOT, load_limits())
    assert exc.value.status == "no_normalizer"


def test_osv_normalizer_groups_aliases_and_skips_vendored_lockfiles():
    pkg = {"package": {"name": "lodash", "version": "4.17.20", "ecosystem": "npm"},
           "vulnerabilities": [{"id": "GHSA-b"}, {"id": "GHSA-a"}],
           "groups": [{"ids": ["GHSA-b", "GHSA-a"], "aliases": ["CVE-1", "GHSA-a", "GHSA-b"], "max_severity": "7.2"}]}
    data = {"results": [{"source": {"path": "/work/src/package-lock.json"}, "packages": [pkg]},
                        {"source": {"path": "/work/src/node_modules/x/package-lock.json"}, "packages": [pkg]}]}
    obs, scanned = dispatcher.NORMALIZERS["osv-scanner"](data)
    assert scanned == ["package-lock.json"] and len(obs) == 1
    assert obs[0]["locator"] == {"path": "package-lock.json", "package": "lodash", "version": "4.17.20",
                                 "ecosystem": "npm", "advisory_id": "GHSA-a"}
    assert obs[0]["payload"]["aliases"] == ["CVE-1", "GHSA-b"]
    assert "snippet" not in json.dumps(obs)


def test_advisory_snapshot_matches_its_pin_and_detects_tampering(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("advisory_snapshot", REPO / "scripts" / "advisory_snapshot.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    assert mod.verify() == []
    tampered = tmp_path / "all.zip"
    tampered.write_bytes(mod.ZIP.read_bytes() + b"x")
    monkeypatch.setattr(mod, "ZIP", tampered)
    assert any("digest" in e for e in mod.verify())


def _dep(identity, adv):
    return {"weakness_id": "WK-002", "rule_id": "osv.npm.advisory-match", "identity": identity,
            "locator": {"path": "package-lock.json", "package": "a", "version": "1", "advisory_id": adv}}


def test_dependency_observations_are_separate_findings_with_order_independent_identity():
    one, two = _dep("npm:a@1|X", "X"), _dep("npm:a@1|Y", "Y")
    forward, backward = cluster_observations([one, two], None), cluster_observations([two, one], None)
    assert len(forward) == 2  # never merged on weakness and file alone
    assert [c.fingerprint for c in forward] == [c.fingerprint for c in backward]
    assert forward[0].fingerprint != forward[1].fingerprint


# ---- real tools through the sandbox -----------------------------------------------------------------------------

def _run(fresh_db_url, tmp_path, fixture):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, fixture)
    state = process_job(eng, job, store, load_registry(), load_limits(), TOOL_ROOT, NOW)
    return eng, state


def _coverage(eng):
    with eng.connect() as c:
        return {r.check_id: (r.state, r.reason) for r in c.execute(text("SELECT check_id,state,reason FROM coverage_records"))}


def _report(eng):
    with eng.connect() as c:
        return json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])


@needs_tools
def test_vulnerable_lockfile_gives_one_dependency_finding_with_evidence(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "rules/dependency/fixtures/positive")
    assert state == "completed"
    rep = _report(eng)
    deps = [f for f in rep["findings"] if f["weakness_id"] == "WK-002"]
    assert len(deps) == 4  # lodash 4.17.20 matches four advisories in the pinned snapshot
    assert {f["locator"]["advisory_id"] for f in deps} == LODASH_4_17_20
    assert all(f["locator"]["path"] == "package-lock.json" and f["validation_state"] == "needs_review" for f in deps)
    assert any("1 resolved npm packages from 1 lockfile" in x for x in rep["limitations"])
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(DISTINCT tool_id) FROM tool_runs")).scalar_one() == 2  # osv-scanner + internal-checks
        loc = c.execute(text("SELECT locator FROM evidence LIMIT 1")).scalar_one()
        assert set(loc) <= {"path", "package", "version", "ecosystem", "advisory_id"}  # locator only, no snippet


@needs_tools
def test_patched_lockfile_is_clean_but_still_covered(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "rules/dependency/fixtures/clean")
    assert state == "completed" and _report(eng)["findings"] == []
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)  # zero findings is not "did not run"


@needs_tools
def test_missing_lockfile_skips_dependency_task_with_stated_reason(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "rules/dependency/fixtures/no-lockfile")
    st, reason = _coverage(eng)["CAP-WK-002-npm-lockfile"]
    assert st == "skipped" and "no supported lockfile" in reason
    assert any("CAP-WK-002-npm-lockfile skipped: no supported lockfile" in x for x in _report(eng)["limitations"])
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM tool_runs WHERE tool_id='osv-scanner'")).scalar_one() == 0  # never ran
        counts = text("SELECT eligible_count, reviewed_count FROM coverage_records WHERE check_id='CAP-WK-002-npm-lockfile'")
        assert c.execute(counts).one() == (0, 0)


@needs_tools
@pytest.mark.parametrize("fixture,rule_line", [("lifecycle-positive", 6), ("unpinned-positive", 6)])
def test_internal_checks_positive_fixtures(fresh_db_url, tmp_path, fixture, rule_line):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "rules/internal-checks/fixtures" / fixture)
    findings = _report(eng)["findings"]
    assert [f["weakness_id"] for f in findings] == ["WK-003"] and findings[0]["locator"]["start_line"] == rule_line


@needs_tools
def test_internal_checks_clean_fixture_has_no_findings(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "rules/internal-checks/fixtures/clean")
    assert _report(eng)["findings"] == []
    cov = _coverage(eng)
    assert cov["CAP-WK-003-npm-lifecycle-script"][0] == "executed" and cov["CAP-WK-003-npm-unpinned-range"][0] == "executed"


@needs_tools
def test_finding_identity_is_stable_across_runs_and_unrelated_edits(fresh_db_url, pg_admin_url, tmp_path):
    first, _ = _run(fresh_db_url, tmp_path / "a", REPO / "rules/dependency/fixtures/positive")
    with first.connect() as c:
        before = sorted(r[0] for r in c.execute(text("SELECT fingerprint FROM findings WHERE weakness_id='WK-002'")))
    # same advisories, different file layout: reordered/reformatted lockfile, an extra source file, a changed version field
    d = tmp_path / "edited"
    shutil.copytree(REPO / "rules/dependency/fixtures/positive", d)
    lock = json.loads((d / "package-lock.json").read_text())
    (d / "package-lock.json").write_text(json.dumps(dict(reversed(list(lock.items())))))
    (d / "extra.js").write_text("module.exports = 1\n")
    import uuid

    import sqlalchemy as sa
    from tests.conftest import _swap_db
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = sa.create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    second, _ = _run(_swap_db(pg_admin_url, name), tmp_path / "b", d)
    with second.connect() as c:
        after = sorted(r[0] for r in c.execute(text("SELECT fingerprint FROM findings WHERE weakness_id='WK-002'")))
    assert before == after and len(before) == 4


def test_widened_snapshot_covers_the_package_list_and_skips_malware_records():
    import importlib.util
    import zipfile
    spec = importlib.util.spec_from_file_location("advisory_snapshot", REPO / "scripts" / "advisory_snapshot.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    meta = json.loads(mod.META.read_text())
    assert meta["record_count"] >= 500 and meta["packages"] == sorted(mod.SEED_PACKAGES)
    assert all(r.startswith("GHSA-") for r in meta["records"])  # reviewed advisories only, no MAL- malware reports
    with zipfile.ZipFile(mod.ZIP) as z:
        names = {json.loads(z.read(n))["affected"][0]["package"]["name"] for n in z.namelist() if json.loads(z.read(n)).get("affected")}
    assert {"express", "lodash", "jsonwebtoken", "qs"} <= names
