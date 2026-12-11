"""R1.2 rule packs against real Semgrep in the sandbox: every capability's positive and clean fixture, files the
uploaded repository tries to hide from the scanner, and real exclusions. No mocks of the tool."""
from __future__ import annotations

import importlib.util
import io
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config, run_attempt
from tests.helpers import make_world, pin_scope
from tests.test_pipeline_e2e import NOW, TOOL_ROOT
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.runner import run_registered_tool
from tracex.deterministic.plan import assemble_rule_dir
from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

needs_tool = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                reason=tool_reason("semgrep", bubblewrap=True))

_spec = importlib.util.spec_from_file_location("tx_runner", repo_root() / "sandbox" / "runner" / "runner.py")
runner = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(runner)  # type: ignore[union-attr]


def _all_files(d: Path) -> list[str]:
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())


def _zip_tree(files: dict[str, str]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, body in sorted(files.items()):
            z.writestr(name, body)
    return b.getvalue()


def _run_zip(fresh_db_url, tmp_path, files: dict[str, str]):  # type: ignore[no-untyped-def]
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng, with_job=True)
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, _zip_tree(files))
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        version = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                                 "VALUES (:p,:a,:k,:v,:d,:s) RETURNING id"),
                            {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size}).scalar_one()
        pin_scope(c, project_id=w["project_id"], run_id=w["run_id"], artifact_version_id=version)
        job = leases.claim_next(c, "w1", NOW, 60)
    state = process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
        cov = {r.check_id: (r.state, r.reason, r.eligible_count, r.reviewed_count)
               for r in c.execute(text("SELECT check_id, state, reason, eligible_count, reviewed_count FROM coverage_records"))}
    return state, rep, cov


# ---- runner: explicit targets -------------------------------------------------------------------------------

def test_runner_names_every_target_and_never_the_whole_tree() -> None:
    tool = json.loads((repo_root() / "catalog" / "tools" / "semgrep.json").read_text())
    argv = runner.expand_argv(tool["argv"], {"{tool_root}": "/t"}, ["a.js", "src/b.ts"])
    assert argv[-2:] == ["/work/src/a.js", "/work/src/src/b.ts"] and "/work/src" not in argv
    assert "--disable-nosem" in argv and "--no-git-ignore" in argv and "--metrics=off" in argv


@pytest.mark.parametrize("bad", [None, [], ["../x.js"], ["/etc/passwd"], ["-f"], ["a//b.js"], ["./a.js"], ["a\0b.js"], [3]])
def test_runner_rejects_missing_or_unsafe_targets(bad) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(runner.RunnerError):
        runner.expand_targets(bad)


def test_dispatcher_does_not_scan_the_tree_when_nothing_is_eligible(tmp_path: Path) -> None:
    (tmp_path / "a.js").write_text("x\n")
    res = run_registered_tool(load_registry(), "semgrep", tmp_path, TOOL_ROOT, load_limits(), targets=[])
    assert res.status == "no_targets" and res.observations == []


# ---- every capability's fixtures, run through the real tool ----------------------------------------------------

#: A positive tree whose defect only exists in an include chain carries the safe half of that chain as well: the module
#: that sets the safe value, and the module that turns the value back on. Those files are expected to report nothing while
#: every other file in the tree reports. Each entry names the files and why they are quiet, so a file that stops
#: reporting, or one that starts, still fails here.
POSITIVE_TREE_QUIET_FILES: dict[str, dict[str, str]] = {
    "CAP-WK-057-transport-security-off": {
        "settings/base.py": "the base module of the chain sets HSTS and the redirect, which is the safe value",
        "settings/override_back_on_production.py": "the module that turns HSTS back on is the safe half of the labelled pair",
    },
}

@needs_tool
# Only the Semgrep capabilities: this test runs a capability's fixtures through Semgrep with its own rule pack, and
# the dependency capabilities' rules are built into other tools (their fixtures run through the whole pipeline in
# tests/test_dependency_scan.py).
@pytest.mark.parametrize("cap_id", sorted(
    cid for cid, c in load_registry().capabilities.items() if c["tool_id"] == "semgrep"))
def test_capability_positive_fixture_fires_only_its_rule_and_clean_fixture_is_silent(cap_id: str) -> None:
    reg = load_registry()
    cap = reg.capabilities[cap_id]
    repo = repo_root()
    pos, clean = repo / cap["fixtures"]["positive"], repo / cap["fixtures"]["clean"]
    with tempfile.TemporaryDirectory() as d:  # the check's own rules, assembled for this one check only
        rules = assemble_rule_dir(reg, [cap_id], Path(d))
        # one folder for this check, holding its rule and nothing else
        assert _all_files(rules) == [f"{cap_id}/{Path(reg.rules[cap['rule_id']]['file']).name}"]
        hit = run_registered_tool(reg, "semgrep", pos, TOOL_ROOT, load_limits(),
                                  targets=_all_files(pos), rules_dir=rules)
        assert {o["rule_id"] for o in hit.observations} == {cap["rule_id"]}
        quiet = set(POSITIVE_TREE_QUIET_FILES.get(cap_id, {}))
        expected = {p for p in _all_files(pos) if p.endswith((".js", ".ts", ".py"))} - quiet
        assert {o["locator"]["path"] for o in hit.observations} == expected
        assert {o["weakness_id"] for o in hit.observations} == {cap["weakness_id"]}
        none = run_registered_tool(reg, "semgrep", clean, TOOL_ROOT, load_limits(),
                                   targets=_all_files(clean), rules_dir=rules)
    assert none.observations == [] and set(none.scanned_paths) == set(_all_files(clean))  # read, and found nothing


# ---- ignored repository scanner settings ---------------------------------------------------------------------

_CAP_014 = load_registry().capabilities["CAP-WK-014-express-session-httponly"]["fixtures"]["positive"]
POSITIVE = (repo_root() / _CAP_014 / "app.js").read_text()  # weak setting on line 4
HOSTILE = {
    ".semgrepignore": "*\n!.semgrepignore\n",  # tries to hide everything
    ".gitignore": "app.js\nsrc/\n",
    ".semgrep.yml": "rules: []\n",
    ".semgrep/settings.yml": "anonymous_user_id: x\n",
    "src/.semgrepignore": "*.js\n",
}


def _findings(rep: dict) -> list[tuple[str, str, int]]:
    return sorted((f["weakness_id"], f["locator"]["path"], f["locator"]["start_line"]) for f in rep["findings"])


SESSION_HEAD = "const express = require('express');\nconst session = require('express-session');\nconst app = express();\n"


@needs_tool
def test_scanner_settings_inside_the_uploaded_repository_do_not_change_the_result(fresh_db_url, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The same two weak configurations, once as uploaded plainly and once wrapped in everything a repository can use
    to steer Semgrep: ignore files at the root and in a subfolder, .gitignore, a config file, a settings folder and
    inline suppression comments. The findings must be identical."""
    call = "app.use(session({%s\n  secret: 'k',\n  cookie: { secure: true, httpOnly: false },\n}));\n"
    expected = [("WK-014", "app.js", 4), ("WK-014", "src/server.js", 4)]
    hostile = {"app.js": SESSION_HEAD + call % " // nosemgrep", "src/server.js": SESSION_HEAD + call % " // nosem", **HOSTILE}
    state, rep, cov = _run_zip(fresh_db_url, tmp_path, hostile)
    assert state == "completed"
    assert _findings(rep) == expected
    assert cov["CAP-WK-014-express-session-httponly"] == ("executed", None, 2, 2)
    assert rep["exclusions"] == []  # nothing the repository asked to hide became an exclusion


@needs_tool
def test_a_nosemgrep_comment_alone_cannot_suppress_a_finding(fresh_db_url, tmp_path) -> None:  # type: ignore[no-untyped-def]
    body = ("const session = require('express-session');\napp.use(session({ // nosemgrep\n  secret: 'k',\n"
            "  cookie: { httpOnly: false },\n}));\n")
    state, rep, _ = _run_zip(fresh_db_url, tmp_path, {"app.js": body})
    assert state == "completed" and [f["weakness_id"] for f in rep["findings"]] == ["WK-014"]


# ---- real exclusions and inapplicable checks --------------------------------------------------------------------

@needs_tool
def test_exclusions_and_inapplicable_checks_are_reported_with_reasons(fresh_db_url, tmp_path) -> None:  # type: ignore[no-untyped-def]
    files = {
        "package.json": json.dumps({"dependencies": {"express": "4.19.2", "express-session": "1.18.0"}}),
        "app.js": POSITIVE,
        "node_modules/vendor/index.js": POSITIVE,  # dependency code: would match, must not be analysed or reported
        "public/bundle.min.js": POSITIVE,
        "scripts/tool.py": "print(1)\n",
    }
    state, rep, cov = _run_zip(fresh_db_url, tmp_path, files)
    assert state == "completed"  # inapplicable checks are not gaps
    assert _findings(rep) == [("WK-014", "app.js", 4)]
    assert rep["exclusions"] == [{"path": "node_modules/vendor/index.js", "reason": "dependency_directory"},
                                 {"path": "public/bundle.min.js", "reason": "minified_bundle"}]
    assert cov["CAP-WK-014-express-session-httponly"] == ("executed", None, 1, 1)
    state_, reason, eligible, reviewed = cov["CAP-WK-016-cors-any-origin-credentials"]
    assert (state_, eligible, reviewed) == ("not_applicable", 0, 0) and "cors" in reason
    inapplicable = {n["check_id"] for n in rep["not_applicable"]}
    assert inapplicable == {check for check, row in cov.items() if row[0] == "not_applicable"}
    assert {
        "CAP-WK-015-errorhandler-unconditional", "CAP-WK-016-cors-any-origin-credentials",
        "CAP-WK-018-npm-insecure-lockfile-source", "CAP-WK-019-npm-insecure-npmrc",
        "CAP-WK-002-pypi-lockfile", "CAP-WK-015-flask-debug", "CAP-WK-015-django-debug",
        "CAP-WK-016-fastify-cors", "CAP-WK-016-nestjs-cors", "CAP-WK-016-koa-cors",
    } <= inapplicable


NO_JAVASCRIPT_EXPECTED: dict[str, str] = {
    "CAP-WK-001-express-session": "not_applicable",
    "CAP-WK-014-express-session-httponly": "not_applicable",
    "CAP-WK-015-errorhandler-unconditional": "not_applicable",
    "CAP-WK-016-cors-any-origin-credentials": "not_applicable",
    "CAP-WK-002-npm-lockfile": "skipped",
    # the lockfile capabilities 1.5 and 1.5b added: no lockfile of theirs in this tree, so a documented skip
    "CAP-WK-002-pnpm-lockfile": "skipped",
    "CAP-WK-002-poetry-lockfile": "skipped",
    # the request-to-sink flow checks: this tree carries main.py, so each of them runs on it and reports nothing
    "CAP-WK-041-shell-command-built-string": "executed",
    "CAP-WK-042-code-evaluated-from-value": "executed",
    "CAP-WK-043-sql-statement-built-strings": "executed",
    "CAP-WK-044-html-response-unencoded": "executed",
    "CAP-WK-046-upload-served-scriptable-ext": "executed",
    "CAP-WK-049-request-path-built-filename": "executed",
    "CAP-WK-050-unsafe-object-loader-untrusted": "executed",
    "CAP-WK-051-authz-from-client-role": "executed",
    "CAP-WK-047-exception-detail-to-client": "executed",
    "CAP-WK-048-failure-path-fails-open": "executed",
    "CAP-WK-052-request-url-outbound": "executed",
    "CAP-WK-053-csrf-exempt-route": "executed",
    "CAP-WK-045-archive-extract-entry-paths": "executed",
    # the route-guard pair 5.2 added: main.py carries no route, so both run on it and report nothing
    "CAP-WK-085-route-without-auth-guard": "executed",
    "CAP-WK-086-route-without-authz-check": "executed",
    # the one 5.2 configuration concept that is a flow check rather than a Semgrep rule: it reads main.py, finds no
    # view and reports nothing
    "CAP-WK-060-drf-view-drops-authentication": "executed",
    "CAP-WK-002-pypi-lockfile": "not_applicable",  # no when_missing: nothing to run on is not applicable
    "CAP-WK-002-yarn-lockfile": "skipped",
    "CAP-WK-002-go-mod": "skipped",
    "CAP-WK-002-cargo-lockfile": "skipped",
    "CAP-WK-002-maven-pom": "skipped",
    "CAP-WK-003-npm-lifecycle-script": "not_applicable",
    "CAP-WK-003-npm-unpinned-range": "not_applicable",
    "CAP-WK-017-npm-non-registry-dependency": "not_applicable",
    "CAP-WK-018-npm-insecure-lockfile-source": "not_applicable",
    "CAP-WK-019-npm-insecure-npmrc": "not_applicable",
    "CAP-WK-025-aws-access-token": "executed",
    "CAP-WK-025-generic-api-key": "executed",
    # the five rules 1.4 added to the pinned gitleaks set: they apply to every file, so they execute here too
    "CAP-WK-035-gcp-api-key": "executed",
    "CAP-WK-036-github-pat": "executed",
    "CAP-WK-036-github-fine-grained-pat": "executed",
    "CAP-WK-036-gitlab-pat": "executed",
    "CAP-WK-037-private-key": "executed",
    # the connection-URI rule reads every file too, so it executes on a tree with no .env in it and reports nothing
    "CAP-WK-038-connection-uri-password": "executed",
}

@needs_tool
def test_repository_without_javascript_runs_only_the_tree_tool_and_the_rest_is_not_applicable(fresh_db_url, tmp_path) -> None:  # type: ignore[no-untyped-def]
    state, rep, cov = _run_zip(fresh_db_url, tmp_path, {"main.py": "print(1)\n", "README.md": "x\n"})
    assert state == "completed" and rep["findings"] == []
    # a repository with no JavaScript: the Semgrep checks have nothing in a supported language, the package.json
    # check has no package.json, and the dependency task is skipped for want of a lockfile (R1.2 C3/C4, C6).
    # gitleaks reads every file whatever the language, so the two secrets checks execute on this tree as well.
    expected = NO_JAVASCRIPT_EXPECTED
    assert {cid: cov[cid][0] for cid in expected} == expected
    assert all(v[0] == "not_applicable" for cid, v in cov.items() if cid not in expected)
    assert cov["CAP-WK-001-express-session"][1] == "no files in a supported language"
    assert cov["CAP-WK-003-npm-lifecycle-script"][1] == "no package.json in the snapshot"
    assert "lockfile" in cov["CAP-WK-002-npm-lockfile"][1]


def test_every_quiet_file_is_a_file_the_positive_tree_actually_has() -> None:
    """An entry naming a file the tree does not carry, or a capability that is not one, hides a file that stopped firing."""
    reg = load_registry()
    for cap_id, files in POSITIVE_TREE_QUIET_FILES.items():
        assert cap_id in reg.capabilities, cap_id
        tree = repo_root() / reg.capabilities[cap_id]["fixtures"]["positive"]
        for rel, why in files.items():
            assert (tree / rel).is_file(), (cap_id, rel)
            assert why.strip(), (cap_id, rel)
