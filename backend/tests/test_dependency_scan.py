"""R1.2 dependency task (C4, C3): lockfile parsing, offline OSV matching, second tool, normalizers, snapshot pin.

The tool tests run the real osv-scanner and the real internal checks inside the sandbox (no mocks). They need
osv-scanner at /tmp/sg/bin/osv-scanner (CI installs it, pinned and checksummed) and bubblewrap.
"""
from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import text
from tests.conftest import run_attempt
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch import failure, normalizers, runner
from tracex.engine.run import process_job
from tracex.modules.dependencies.lockfiles import LockfileError, find_lockfiles, parse_npm_lock
from tracex.modules.findings.identity import cluster_observations

REPO = repo_root()
# Advisories in the pinned snapshot that cover lodash 4.17.20 (ranges read from the records, see SNAPSHOT.json)
LODASH_4_17_20 = {"GHSA-29mw-wpgm-hmr9", "GHSA-35jh-r3h4-6jhm", "GHSA-r5fr-rjxr-66jc", "GHSA-xxjr-mmjv-4gpg"}
needs_tools = pytest.mark.skipif(
    not (TOOL_ROOT / "bin" / "osv-scanner").exists() or shutil.which("bwrap") is None,
    reason=tool_reason("osv-scanner", bubblewrap=True))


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


@pytest.mark.parametrize("doc", [
    {}, {"lockfileVersion": True}, {"lockfileVersion": 2, "packages": [], "dependencies": {}},
    {"lockfileVersion": 3, "dependencies": {}},
    {"lockfileVersion": 3, "packages": {"node_modules/lib": {"name": ["lib"], "version": "1"}}},
    {"lockfileVersion": 3, "packages": {"node_modules/lib": {"name": 4, "version": "1"}}},
    {"lockfileVersion": 3, "packages": {"node_modules/lib": {"version": {}}}},
    {"dependencies": {"a": {"version": "1", "dependencies": []}}},
    # A package entry that is not a record, and the two ways a legacy record is unusable.
    {"lockfileVersion": 3, "packages": {"node_modules/lib": "1.0.0"}},
    {"lockfileVersion": 1, "dependencies": {"a": "1.0.0"}},
    {"lockfileVersion": 1, "dependencies": {"a": {"version": 1}}},
])
def test_incomplete_npm_inventory_is_reported_as_a_lockfile_error(doc):
    with pytest.raises(LockfileError):
        parse_npm_lock("package-lock.json", json.dumps(doc))


def test_empty_package_maps_and_legacy_v2_tree_are_still_valid():
    for doc in ({"dependencies": {}}, {"lockfileVersion": 3, "packages": {"": {}}}):
        assert parse_npm_lock("package-lock.json", json.dumps(doc)).packages == ()
    legacy = {"lockfileVersion": 2, "dependencies": {"a": {"version": "1.0"}}}
    assert parse_npm_lock("package-lock.json", json.dumps(legacy)).packages == (("a", "1.0"),)


def test_lockfile_detection_ignores_vendored_copies():
    paths = ["package-lock.json", "web/yarn.lock", "node_modules/x/package-lock.json", "pnpm-lock.yaml", "src/a.js"]
    assert find_lockfiles(paths) == ["package-lock.json", "pnpm-lock.yaml", "web/yarn.lock"]


# ---- registry, normalizers, snapshot pin ------------------------------------------------------------------------

def test_registry_knows_both_new_tools_and_is_valid():
    reg = load_registry()
    assert reg.errors == []
    assert {"semgrep", "osv-scanner", "internal-checks"} <= set(reg.tools)
    # a builtin rule belongs to the pack its tool runs, so the manifest and the capability name the same pack
    assert reg.rules["osv.npm.advisory-match"]["pack"] == "builtin:osv-scanner"  # the tool declares it; no pack folder
    assert reg.rules["ic.npm.lifecycle-script"]["pack"] == "builtin:internal-checks"
    assert set(reg.tools) == set(normalizers.NORMALIZERS)  # every registered tool has a normalizer


def test_dangling_builtin_rule_is_detected(tmp_path):
    shutil.copytree(REPO / "catalog", tmp_path / "catalog")
    # Every capability that cites the rule has to go, not one of them: npm, yarn and pnpm lockfiles all match against
    # the same builtin rule, so removing one leaves the rule referenced and the error this test looks for absent.
    for cap in ("CAP-WK-002-npm-lockfile", "CAP-WK-002-yarn-lockfile", "CAP-WK-002-pnpm-lockfile"):
        shutil.rmtree(tmp_path / "catalog" / "checks" / cap)
    assert any("not referenced by any capability" in e for e in load_registry(tmp_path).errors)


def test_tool_without_normalizer_fails_loudly(monkeypatch, tmp_path):
    monkeypatch.delitem(normalizers.NORMALIZERS, "internal-checks")
    src = REPO / "catalog/checks/CAP-WK-003-npm-lifecycle-script/fixtures/clean"
    if shutil.which("bwrap") is None:
        pytest.skip("needs bubblewrap")
    # internal-checks is standard-library only and installs no tool, so the runner only needs a tool root that exists
    # to bind. An empty temp dir keeps this test off the /tmp/sg install the semgrep and osv-scanner tests need.
    tool_root = tmp_path / "tool-root"
    tool_root.mkdir()
    with pytest.raises(failure.ToolFailure) as exc:
        runner.run_registered_tool(load_registry(), "internal-checks", src, tool_root, load_limits())
    assert exc.value.status == "no_normalizer"


def test_osv_normalizer_groups_aliases_and_skips_vendored_lockfiles():
    pkg = {"package": {"name": "lodash", "version": "4.17.20", "ecosystem": "npm"},
           "vulnerabilities": [{"id": "GHSA-b"}, {"id": "GHSA-a"}],
           "groups": [{"ids": ["GHSA-b", "GHSA-a"], "aliases": ["CVE-1", "GHSA-a", "GHSA-b"], "max_severity": "7.2"}]}
    data = {"results": [{"source": {"path": "/work/src/package-lock.json"}, "packages": [pkg]},
                        {"source": {"path": "/work/src/node_modules/x/package-lock.json"}, "packages": [pkg]}]}
    _adapted = normalizers.NORMALIZERS["osv-scanner"](data, load_registry().tools["osv-scanner"])
    obs, scanned = _adapted.observations, _adapted.scanned
    assert [(e.reason, e.count) for e in _adapted.exclusions] == [("vendored_copy", 1)]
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


def test_a_missing_advisory_snapshot_is_named_with_the_command_that_builds_it(tmp_path, monkeypatch):
    """A copy without the committed snapshot says what is missing and how to build it, not a traceback."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("advisory_snapshot", REPO / "scripts" / "advisory_snapshot.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    monkeypatch.setattr(mod, "META", tmp_path / "SNAPSHOT.json")
    monkeypatch.setattr(mod, "ZIP", tmp_path / "all.zip")
    errors = mod.verify()
    assert len(errors) == 1
    # The command, because the fix is a person's: it fetches the export and the result is committed.
    assert "scripts/advisory_snapshot.py build" in errors[0]
    assert str(tmp_path) in errors[0]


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
    state = process_job(run_attempt(eng, job, store))
    return eng, state


def _coverage(eng):
    with eng.connect() as c:
        return {r.check_id: (r.state, r.reason) for r in c.execute(text("SELECT check_id,state,reason FROM coverage_records"))}


def _report(eng):
    with eng.connect() as c:
        return json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])


@needs_tools
def test_vulnerable_lockfile_gives_one_dependency_finding_with_evidence(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/positive")
    assert state == "completed"
    rep = _report(eng)
    deps = [f for f in rep["findings"] if f["weakness_id"] == "WK-002"]
    assert len(deps) == 4  # lodash 4.17.20 matches four advisories in the pinned snapshot
    assert {f["locator"]["advisory_id"] for f in deps} == LODASH_4_17_20
    # CAP-WK-002-npm-lockfile is supported since the 26 December 2026 scan, so its findings reach E3 and validate
    assert all(f["locator"]["path"] == "package-lock.json" and f["validation_state"] == "validated" for f in deps)
    assert any("1 resolved packages from 1 lockfile" in x for x in rep["limitations"])
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)
    with eng.connect() as c:
        # osv-scanner, internal-checks and gitleaks: the secrets check applies to every file, so it runs here too.
        assert c.execute(text("SELECT count(DISTINCT tool_id) FROM tool_runs")).scalar_one() == 3
        loc = c.execute(text("SELECT locator FROM evidence LIMIT 1")).scalar_one()
        assert set(loc) <= {"path", "package", "version", "ecosystem", "advisory_id"}  # locator only, no snippet


@needs_tools
def test_an_advisory_observation_keeps_its_own_kind_through_the_commit(fresh_db_url, tmp_path):
    """The advisory family's predicate reads `kind`, so the kind has to survive the commit.

    Every observation used to be written as `rule_match`, which made `package_version_in_pinned_advisory` fail on
    every finding however good the match was, so a PyPI advisory candidate could not reach E3. This reads the rows
    back rather than the finding: whether the finding validates is the fixture suite's job, and this is the step
    between them.
    """
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/positive")
    assert state == "completed"
    with eng.connect() as c:
        rows = c.execute(text("SELECT rule_id, kind FROM observations")).all()
    assert rows
    assert any(r.kind == "dependency_advisory" for r in rows)
    assert {(r.rule_id.startswith("osv."), r.kind) for r in rows} <= {(True, "dependency_advisory"),
                                                                     (False, "rule_match")}


@needs_tools
def test_patched_lockfile_is_clean_but_still_covered(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/clean")
    assert state == "completed" and _report(eng)["findings"] == []
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)  # zero findings is not "did not run"


@needs_tools
def test_missing_lockfile_skips_dependency_task_with_stated_reason(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/no_lockfile")
    st, reason = _coverage(eng)["CAP-WK-002-npm-lockfile"]
    assert st == "skipped" and "no supported lockfile" in reason
    assert any("CAP-WK-002-npm-lockfile skipped: no supported lockfile" in x for x in _report(eng)["limitations"])
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM tool_runs WHERE tool_id='osv-scanner'")).scalar_one() == 0  # never ran
        counts = text("SELECT eligible_count, reviewed_count FROM coverage_records WHERE check_id='CAP-WK-002-npm-lockfile'")
        assert c.execute(counts).one() == (0, 0)


@needs_tools
@pytest.mark.parametrize("check,rule_line", [("CAP-WK-003-npm-lifecycle-script", 6),
                                            ("CAP-WK-003-npm-unpinned-range", 6)])
def test_internal_checks_positive_fixtures(fresh_db_url, tmp_path, check, rule_line):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks" / check / "fixtures/positive")
    findings = _report(eng)["findings"]
    assert [f["weakness_id"] for f in findings] == ["WK-003"] and findings[0]["locator"]["start_line"] == rule_line


@needs_tools
def test_internal_checks_clean_fixture_has_no_findings(fresh_db_url, tmp_path):
    eng, state = _run(fresh_db_url, tmp_path, REPO / "catalog/checks/CAP-WK-003-npm-lifecycle-script/fixtures/clean")
    assert _report(eng)["findings"] == []
    cov = _coverage(eng)
    assert cov["CAP-WK-003-npm-lifecycle-script"][0] == "executed" and cov["CAP-WK-003-npm-unpinned-range"][0] == "executed"


@needs_tools
def test_finding_identity_is_stable_across_runs_and_unrelated_edits(fresh_db_url, pg_admin_url, tmp_path):
    first, _ = _run(fresh_db_url, tmp_path / "a", REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/positive")
    with first.connect() as c:
        before = sorted(r[0] for r in c.execute(text("SELECT fingerprint FROM findings WHERE weakness_id='WK-002'")))
    # same advisories, different file layout: reordered/reformatted lockfile, an extra source file, a changed version field
    d = tmp_path / "edited"
    shutil.copytree(REPO / "catalog/checks/CAP-WK-002-npm-lockfile/fixtures/positive", d)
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


# ---- yarn.lock and pnpm-lock.yaml inventory (R1.2 C4 follow-up) ---------------------------------------------------

from tracex.modules.dependencies.lockfiles import parse_lockfile, parse_pnpm_lock, parse_yarn_lock  # noqa: E402

YARN_V1 = '''# yarn lockfile v1


"@scope/pkg@^1.0.0", "@scope/pkg@^1.1.0":
  version "1.2.0"
  resolved "https://registry.yarnpkg.com/@scope/pkg/-/pkg-1.2.0.tgz#abc"

lodash@^4.17.0, lodash@~4.17.10:
  version "4.17.15"
  dependencies:
    other "^1.0.0"
'''
YARN_BERRY = '''__metadata:
  version: 6

"lodash@npm:^4.17.0":
  version: 4.17.21
  resolution: "lodash@npm:4.17.21"

"app@workspace:.":
  version: 0.0.0-use.local
  resolution: "app@workspace:."
'''
PNPM_V9 = """lockfileVersion: '9.0'
packages:
  lodash@4.17.21:
    resolution: {integrity: sha512-x}
  '@scope/pkg@1.2.0(react@18.2.0)':
    resolution: {integrity: sha512-y}
snapshots:
  lodash@4.17.21: {}
"""
PNPM_V6 = ("lockfileVersion: '6.0'\npackages:\n  /lodash@4.17.21:\n    resolution: {integrity: x}\n"
           "  /@scope/pkg@1.2.0(react@18.2.0):\n    resolution: {integrity: y}\n")
PNPM_V5 = ("lockfileVersion: 5.4\npackages:\n  /lodash/4.17.21:\n    resolution: {integrity: x}\n"
           "  /@scope/pkg/1.2.0_react@18.2.0:\n    resolution: {integrity: y}\n")
WANT = (("@scope/pkg", "1.2.0"), ("lodash", "4.17.21"))


def test_yarn_classic_and_berry_inventory():
    assert parse_yarn_lock("yarn.lock", YARN_V1).packages == (("@scope/pkg", "1.2.0"), ("lodash", "4.17.15"))
    inv = parse_yarn_lock("yarn.lock", YARN_BERRY)
    assert inv.packages == (("lodash", "4.17.21"),) and inv.lockfile_version == 2  # workspace package is not a dependency


def test_pnpm_v5_v6_v9_inventory_strips_peer_suffix():
    for text_ in (PNPM_V9, PNPM_V6, PNPM_V5):
        assert parse_pnpm_lock("pnpm-lock.yaml", text_).packages == WANT


def test_parse_lockfile_picks_parser_by_name():
    assert parse_lockfile("a/yarn.lock", YARN_V1).packages[1] == ("lodash", "4.17.15")
    assert parse_lockfile("pnpm-lock.yaml", PNPM_V9).packages == WANT
    assert parse_lockfile("package-lock.json", V1).packages == (("a", "1.0.0"), ("b", "2.0.0"))


def test_malformed_and_unsupported_lockfiles_fail_cleanly():
    for bad in ("lockfileVersion: 3\n", "a: [", "- 1\n- 2\n", "lockfileVersion: '9.0'\npackages: [1]\n"):
        with pytest.raises(LockfileError):
            parse_pnpm_lock("pnpm-lock.yaml", bad)
    with pytest.raises(LockfileError):
        parse_yarn_lock("yarn.lock", "this is not a lockfile\n")
    assert parse_yarn_lock("yarn.lock", "").packages == ()
    # a git or tarball source is not an npm version and must not become an inventory row
    odd = "lockfileVersion: '9.0'\npackages:\n  'pkg@https://example.com/x.tgz':\n    resolution: {tarball: x}\n"
    assert parse_pnpm_lock("pnpm-lock.yaml", odd).packages == ()


YARN_VULN = '# yarn lockfile v1\n\n\nlodash@4.17.20:\n  version "4.17.20"\n  resolved "https://registry.yarnpkg.com/lodash/-/lodash-4.17.20.tgz#x"\n'
YARN_BERRY_VULN = '__metadata:\n  version: 6\n\n"lodash@npm:4.17.20":\n  version: 4.17.20\n  resolution: "lodash@npm:4.17.20"\n'
PNPM_VULN = (
    "lockfileVersion: '9.0'\n\nimporters:\n  .:\n    dependencies:\n      lodash:\n"
    "        specifier: 4.17.20\n        version: 4.17.20\n\n"
    "packages:\n  lodash@4.17.20:\n    resolution: {integrity: sha512-x}\n"
)


@needs_tools
@pytest.mark.parametrize("name,body", [("yarn.lock", YARN_VULN), ("yarn.lock", YARN_BERRY_VULN), ("pnpm-lock.yaml", PNPM_VULN)])
def test_yarn_and_pnpm_lockfiles_are_matched_against_the_snapshot(fresh_db_url, tmp_path, name, body):
    fx = tmp_path / "fx"
    fx.mkdir()
    (fx / "package.json").write_text('{"name": "fx", "version": "1.0.0", "dependencies": {"lodash": "4.17.20"}}\n')
    (fx / name).write_text(body)
    eng, state = _run(fresh_db_url, tmp_path / "run", fx)
    assert state == "completed"
    rep = _report(eng)
    deps = [f for f in rep["findings"] if f["weakness_id"] == "WK-002"]
    assert {f["locator"]["advisory_id"] for f in deps} == LODASH_4_17_20
    assert all(f["locator"]["path"] == name for f in deps)
    assert any("1 resolved packages from 1 lockfile" in x for x in rep["limitations"])
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)


@needs_tools
def test_patched_yarn_lockfile_is_clean(fresh_db_url, tmp_path):
    fx = tmp_path / "fx"
    fx.mkdir()
    (fx / "package.json").write_text('{"name": "fx", "version": "1.0.0", "dependencies": {"lodash": "4.18.1"}}\n')
    (fx / "yarn.lock").write_text(YARN_VULN.replace("4.17.20", "4.18.1"))
    eng, state = _run(fresh_db_url, tmp_path / "run", fx)
    assert state == "completed" and [f for f in _report(eng)["findings"] if f["weakness_id"] == "WK-002"] == []
    assert _coverage(eng)["CAP-WK-002-npm-lockfile"] == ("executed", None)


def test_berry_workspace_only_lockfile_has_no_dependencies():
    """A Berry lockfile whose only entry is the workspace project itself inventories nothing."""
    only_workspace = '__metadata:\n  version: 6\n\n"app@workspace:.":\n  version: 0.0.0-use.local\n  resolution: "app@workspace:."\n'
    assert parse_yarn_lock("yarn.lock", only_workspace).packages == ()



def _snapshot_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("advisory_snapshot", REPO / "scripts" / "advisory_snapshot.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def test_snapshot_covers_every_reviewed_npm_advisory_not_a_package_list():
    """C4 widened: every reviewed npm advisory in the OSV export, so a package outside a curated list is still matched."""
    import zipfile
    mod = _snapshot_module()
    meta = json.loads(mod.META.read_text())
    assert meta["format"] == 2 and meta["record_count"] == len(meta["records"]) > 5000
    assert meta["package_count"] > 2000
    assert all(r.startswith("GHSA-") for r in meta["records"])  # reviewed advisories only, no MAL- malware reports
    with zipfile.ZipFile(mod.ZIP) as z:
        docs = [json.loads(z.read(n)) for n in z.namelist()]
    assert not any(d.get("withdrawn") for d in docs)
    names = {a["package"]["name"] for d in docs for a in d.get("affected", []) if a["package"]["ecosystem"] == "npm"}
    assert len(names) == meta["package_count"]
    # packages well outside the old 80-package Express list are covered now
    assert {"express", "lodash", "jsonwebtoken", "qs", "minimist", "electron"} <= names


def test_snapshot_selection_keeps_only_reviewed_npm_advisories():
    """The build filters the OSV export: GHSA ids only, not withdrawn, at least one npm package, canonical bytes."""
    import io
    import zipfile
    mod = _snapshot_module()

    def rec(doc_id, ecosystem="npm", withdrawn=None):
        doc = {"id": doc_id, "modified": "2026-12-01T00:00:00Z",
               "affected": [{"package": {"ecosystem": ecosystem, "name": "p"}}]}
        if withdrawn:
            doc["withdrawn"] = withdrawn
        return json.dumps(doc)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("GHSA-keep.json", rec("GHSA-keep"))
        z.writestr("GHSA-withdrawn.json", rec("GHSA-withdrawn", withdrawn="2026-11-01T00:00:00Z"))
        z.writestr("GHSA-pypi.json", rec("GHSA-pypi", ecosystem="PyPI"))
        z.writestr("MAL-2026-1.json", rec("MAL-2026-1"))
    records = mod.select_records(buf.getvalue())
    assert sorted(records) == ["GHSA-keep"]
    assert records["GHSA-keep"].endswith(b"\n") and b'": ' not in records["GHSA-keep"]  # canonical bytes, one line
    assert mod.package_names(records) == ["p"]


# ---- what a scanner may be handed --------------------------------------------------------------------------------

@needs_tools
def test_a_go_tree_is_scanned_at_go_mod_which_the_inventory_does_not_call_a_lockfile(tmp_path):
    """The Go capability's target is go.mod, and the inventory vocabulary lists go.sum instead.

    The gate in front of a lockfile-mode run used to ask the inventory whether the target was a lockfile, so the one
    target the Go scanner can work on was refused before the tool started and the capability failed with a status no
    reader could act on. The scanner's own accepted list is the authority; this is the tree that proves it.
    """
    src = tmp_path / "src"
    src.mkdir()
    (src / "go.mod").write_text("module example.com/fixture\n\ngo 1.21\n\nrequire github.com/dgrijalva/jwt-go v3.2.0+incompatible\n")
    (src / "go.sum").write_text(
        "github.com/dgrijalva/jwt-go v3.2.0+incompatible h1:AeJPa0S7f2Z6b1S0mQkXc0n6lQhM0Xk1pQe9lZ8m0u0=\n")
    result = runner.run_registered_tool(load_registry(), "osv-scanner", src, TOOL_ROOT, load_limits(),
                                        targets=["go.mod"])
    assert result.status == "ok"
    assert result.scanned_paths == ["go.mod"]
    assert [obs["locator"]["package"] for obs in result.observations] == ["github.com/dgrijalva/jwt-go"]
    # The normaliser keeps the group's first id as the locator's advisory id and the rest as aliases, and the Go
    # database's own record is among them: this is the advisory the tool record proves against the pinned snapshot.
    assert "GO-2020-0017" in json.dumps(result.observations[0])


@needs_tools
def test_a_file_the_scanner_does_not_accept_is_still_refused(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "notes.txt").write_text("not a lockfile\n")
    with pytest.raises(failure.ToolFailure) as exc:
        runner.run_registered_tool(load_registry(), "osv-scanner", src, TOOL_ROOT, load_limits(),
                                   targets=["notes.txt"])
    assert exc.value.status == "invalid_dependency_target"


def test_a_tool_whose_own_count_does_not_add_up_is_a_failed_tool_run_not_an_internal_error():
    """TX-087: `AccountingBroken` escaped the normaliser as an unhandled error, so a report that disagreed with itself
    read as something going wrong on our side and coverage recorded no failed tool."""
    from tracex.deterministic.dispatch import runner
    from tracex.deterministic.dispatch.failure import ToolFailure
    from tracex.deterministic.dispatch.normalizers import AccountingBroken
    from tracex.modules.reviews import status

    def broken(_data, _tool):  # noqa: ANN001, ANN202
        raise AccountingBroken("5 result(s) reported, 4 observation(s) built and 0 excluded")

    with pytest.raises(ToolFailure) as caught:
        runner.adapt_output(broken, {}, {"id": "osv-scanner"}, "osv-scanner")
    assert caught.value.status == "output_accounting_broken"
    # Named against the tool, so a failed coverage record can say which one produced the report.
    assert caught.value.tool == "osv-scanner"
    # And it reads as a failed tool to a customer, never as an internal error.
    assert status.reason_code("output_accounting_broken") == "tool_failed"
