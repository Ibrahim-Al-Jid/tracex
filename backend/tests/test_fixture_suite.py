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
from tests.conftest import TOOL_ROOT, _swap_db, alembic_config, run_attempt
from tests.helpers import make_world, relabel_ids, scope_labels
from tests.tool_requirements import tool_reason

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry
from tracex.engine import recovery
from tracex.engine.run import process_job
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore

NOW = datetime(2026, 1, 1, tzinfo=UTC)
HAVE_TOOLS = (TOOL_ROOT / "bin" / "semgrep").exists() and shutil.which("bwrap") is not None
# GitHub Actions sets CI=true, and the backend job installs both tools, so there a missing tool is a failure.
if (os.environ.get("TRACEX_REQUIRE_SEMGREP") == "1" or os.environ.get("CI") == "true") and not HAVE_TOOLS:
    raise RuntimeError(
        f"this run must not skip the fixture suite, but {tool_reason('semgrep', bubblewrap=True)}"
    )
pytestmark = pytest.mark.skipif(not HAVE_TOOLS, reason=tool_reason("semgrep", bubblewrap=True))

REGISTRY = load_registry()
CASES = [(cap["id"], kind, cap["fixtures"][kind]) for cap in sorted(REGISTRY.capabilities.values(), key=lambda c: c["id"])
         for kind in ("positive", "clean") if kind in cap.get("fixtures", {})]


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


def completed_fixture_evidence(db_url: str, cap: dict, payload: dict) -> tuple[list[dict], list[dict]]:
    """Return coverage for this capability and findings backed by its own rule, not only the same weakness."""
    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            evidence_ids = {str(row[0]) for row in connection.execute(text(
                "SELECT id FROM evidence WHERE provenance->>'rule_id' = :rule "
                "AND source_kind = 'tool_observation'"
            ), {"rule": cap["rule_id"]})}
    finally:
        engine.dispose()
    coverage = [row for row in payload["coverage"]["records"] if row["check_id"] == cap["id"]]
    findings = [finding for finding in payload["findings"]
                if finding["weakness_id"] == cap["weakness_id"]
                and any(item["id"] in evidence_ids for item in finding["evidence"])]
    return coverage, findings


def reviewed_evidence(coverage: list[dict]) -> bool:
    """Whether a coverage record shows that this check ran on this tree.

    A tool that reports the files it read shows a positive reviewed count. gitleaks and trivy report what they found
    and not what they read, so their record says exactly that and counts no files (ERR-01); for those, the executed
    state and the record's own words are the evidence, and a positive count is not something to assert.
    """
    return any(row["state"] == "executed"
               and (row["reviewed_count"] > 0 or "does not report which files it read" in (row["reason"] or ""))
               for row in coverage)


def non_exhaustive_note(payload: dict, tool_id: str) -> str | None:
    """The report's own statement that this tool gave no verdict for some checks and claims no exhaustive reporting.

    The output contract, read from the run rather than from a list of checks: a tool that names per-check verdicts but
    does not claim to name every check it evaluated leaves the ones it did not mention unknown, and the report says so
    in one line naming the tool. A tool that does claim exhaustive reporting is not covered by this and keeps the
    older, stricter answer.
    """
    prefix = f"{tool_id}: the tool reported no verdict for "
    for line in payload["limitations"]:
        if line.startswith(prefix) and "does not claim exhaustive reporting" in line:
            return line
    return None


#: The fixture kinds that assert a quiet tree: a tree on which the check must find nothing. They are named, not
#: derived by excluding `positive`, because the silence this suite explains is a property of these trees and a kind
#: nobody listed must not inherit it.
QUIET_KINDS = frozenset({"clean", "fixed", "near_miss"})


def coverage_verdict(payload: dict, cap: dict, coverage: list[dict], kind: str) -> str:
    """What the report says about this check: a reviewed record, a declared silence, or nothing that explains it.

    `reviewed` keeps the strict assertion, and it is the answer whenever a record exists at all - a skipped or failed
    record is something the report has to show and be held to, never something a note elsewhere may excuse - and
    whenever the fixture is not one of :data:`QUIET_KINDS`, where evidence is required whatever the report says.
    `silent` is only a genuinely empty list on a quiet kind, with the tool's own statement in the report that it gave
    no verdict for checks and does not claim exhaustive reporting. `unexplained` is an empty list without that
    statement for this tool, which is a record that went missing and is reported as one.
    """
    if coverage or kind not in QUIET_KINDS:
        return "reviewed"
    return "silent" if non_exhaustive_note(payload, cap["tool_id"]) is not None else "unexplained"


def missing_record(cap_id: str) -> str:
    """Why an empty coverage list is only acceptable when the report itself explains it."""
    return (f"{cap_id}: the report carries no coverage record for this check and does not say the tool gave no verdict "
            f"and claims no exhaustive reporting, so either a record went missing or this tool's silence is a gap")


def assert_non_exhaustive_silence(url: str, payload: dict, cap: dict, note: str) -> None:
    """A quiet tree for a check whose tool named no verdict and does not claim exhaustive reporting.

    Four things, asserted together and none inferred from another: the review says nothing about this weakness; the
    report's limitations name the tool and say it gave no verdict and claims no exhaustive reporting; the tool's own
    run row says it succeeded, rather than that success being inferred from a report existing; and the run is not
    partial for that silence. No coverage row is asserted: a report that does not claim to name every check it
    evaluated cannot warrant one for a check the tool never mentioned, because `executed` and `skipped` would both be
    verdicts the tool did not give.

    An eligible near-miss on this branch proves the target verdict was omitted and that the report names the tool in its
    limitation; it does not prove the target was reviewed.
    """
    check_id = cap["id"]
    assert not [row for row in payload["findings"] if row["weakness_id"] == cap["weakness_id"]], (
        f"{check_id}: a quiet tree produced a finding")
    assert cap["tool_id"] in note, note
    assert payload["partial"] is False, payload["limitations"]
    with create_engine(url).connect() as c:
        unit = c.execute(text("SELECT payload FROM run_checkpoints WHERE run_id = CAST(:r AS uuid) "
                              "AND stage_id = :s ORDER BY generation DESC LIMIT 1"),
                         {"r": payload["run_id"], "s": recovery.UNIT_STATIC_ANALYSIS}).scalar_one()
        states = [row.state for row in c.execute(
            text("SELECT state FROM tool_runs WHERE run_id = CAST(:r AS uuid) AND tool_id = :t"),
            {"r": payload["run_id"], "t": cap["tool_id"]}).all()]
    assert states == ["completed"], (
        f"{check_id}: {cap['tool_id']} did not run to completion on this tree, so its silence is not the silence of a "
        f"successful run: {states}")
    # The per-check evidence, from the committed unit rather than from a tool-level note: this check's own rule id is
    # among the ones the tool gave no verdict for, and the tool is not recorded as having failed.
    assert cap["rule_id"] in set(unit.get("unreported") or ()), (
        f"{check_id}: the run did not record {cap['rule_id']} as a check {cap['tool_id']} gave no verdict for, so "
        f"nothing here shows that this check was left unstated rather than lost")
    assert cap["tool_id"] not in (unit.get("tool_failures") or {}), (
        f"{check_id}: {cap['tool_id']} is recorded as failed on this run, so its silence is not a successful silence")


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
        version = c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:k,:v,:d,:s) RETURNING id"),
            {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size}).scalar_one()
        # The scope's pin, which the review service writes when the review is created.
        c.execute(text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                       "VALUES (:p,:r,:s,:v,'source')"),
                  {"p": w["project_id"], "r": w["run_id"], "s": w["scope_id"], "v": version})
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
    of the files. The scope ids are the third kind, and they are replaced by position rather than by one placeholder,
    because the rollup reports a count against each of them and the counts have to stay attached to the scope they
    belong to.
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
    return relabel_ids(out, scope_labels(payload))


TRIVY_NOTE = ("trivy: the tool reported no verdict for 12 registered checks and does not claim exhaustive reporting, "
              "so whether it evaluated them is unknown")


def test_a_record_that_is_not_reviewed_evidence_is_held_to_the_strict_assertion():
    """The fallback is for a report with nothing to show, not for a record that shows the wrong thing."""
    payload = {"limitations": [TRIVY_NOTE]}
    cap = {"id": "CAP-X", "tool_id": "trivy"}
    skipped = [{"check_id": "CAP-X", "state": "skipped", "reviewed_count": 0, "reason": "read none of the eligible"}]
    assert coverage_verdict(payload, cap, skipped, "clean") == "reviewed"
    failed = [{"check_id": "CAP-X", "state": "failed", "reviewed_count": 0, "reason": "the tool failed"}]
    assert coverage_verdict(payload, cap, failed, "near_miss") == "reviewed"


def test_an_empty_list_without_this_tools_statement_is_unexplained():
    """Silence is only explained by the report saying so about this tool: no note, or another tool's note, fails."""
    cap = {"id": "CAP-X", "tool_id": "trivy"}
    assert coverage_verdict({"limitations": []}, cap, [], "clean") == "unexplained"
    other_tool = {"limitations": ["semgrep: the tool reported no verdict for 3 registered checks and does not claim "
                                 "exhaustive reporting, so whether it evaluated them is unknown"]}
    assert coverage_verdict(other_tool, cap, [], "fixed") == "unexplained"


def test_a_positive_fixture_never_reaches_the_silence_fallback():
    """Evidence is required for a positive whatever the report says, so an empty list there stays a failure."""
    assert coverage_verdict({"limitations": [TRIVY_NOTE]}, {"id": "CAP-X", "tool_id": "trivy"}, [],
                            "positive") == "reviewed"


def test_a_kind_outside_the_quiet_three_is_never_explained():
    """The fallback names the quiet kinds, so a kind nobody listed cannot borrow their silence."""
    payload = {"limitations": [TRIVY_NOTE]}
    cap = {"id": "CAP-X", "tool_id": "trivy"}
    assert coverage_verdict(payload, cap, [], "partial") == "reviewed"
    assert coverage_verdict(payload, cap, [], "reintroduced") == "reviewed"


def test_every_capability_has_both_fixtures():
    for cap in REGISTRY.capabilities.values():
        assert {"positive", "clean"} <= set(cap.get("fixtures", {})), f"{cap['id']} needs a positive and a clean fixture"


#: The one fixture whose run cannot complete, and why. A Python project whose requirements file pins no version has
#: nothing for the advisory check to resolve, osv-scanner says so by exiting 128, and the run reports that as a failed
#: check rather than a skip: a security scanner does not call an unchecked dependency scan completed. The run stays
#: partial, and the reason has to be named in the report, not just the state.
#: The capabilities whose `supported` state this suite proves end to end: their positive fixture has to publish a
#: `validated` finding at E3. A promotion adds its id here in the same change, which is what makes the claim testable.
E3_PROVEN = {"CAP-WK-001-express-session", "CAP-WK-002-pypi-lockfile",
             "CAP-WK-025-aws-access-token", "CAP-WK-017-npm-non-registry-dependency",
             "CAP-WK-016-cors-any-origin-credentials"}

# Named separately so an unproved state edit cannot opt itself into the promotion proof.
PHASE5_PROMOTED = {
    "CAP-WK-014-django-cookie-httponly",
    "CAP-WK-014-flask-cookie-httponly",
    "CAP-WK-015-django-debug",
    "CAP-WK-015-flask-debug",
    "CAP-WK-027-kubernetes-use-specific-tags",
    "CAP-WK-033-kubernetes-no-mounted-hostpath",
    "CAP-WK-033-kubernetes-no-privileged-containers",
    "CAP-WK-034-kubernetes-no-auto-mount-service-token",
    "CAP-WK-035-gcp-api-key",
    "CAP-WK-036-github-fine-grained-pat",
    "CAP-WK-036-github-pat",
    "CAP-WK-036-gitlab-pat",
    "CAP-WK-037-private-key",
    "CAP-WK-038-connection-uri-password",
    "CAP-WK-039-aws-s3-block-public-acls",
    "CAP-WK-001-django-cookie-secure",
    "CAP-WK-001-flask-cookie-secure",
    "CAP-WK-028-dockerfile-remote-add",
    "CAP-WK-029-dockerfile-download-execute",
    "CAP-WK-041-shell-command-built-string",
    "CAP-WK-042-code-evaluated-from-value",
    "CAP-WK-043-sql-statement-built-strings",
    "CAP-WK-044-html-response-unencoded",
    "CAP-WK-045-archive-extract-entry-paths",
    "CAP-WK-046-upload-served-scriptable-ext",
    "CAP-WK-047-exception-detail-to-client",
    "CAP-WK-048-failure-path-fails-open",
    "CAP-WK-049-request-path-built-filename",
    "CAP-WK-050-unsafe-object-loader-untrusted",
    "CAP-WK-051-authz-from-client-role",
    "CAP-WK-052-request-url-outbound",
    "CAP-WK-053-csrf-exempt-route",
    "CAP-WK-054-session-cookie-samesite-none",
    "CAP-WK-055-django-secret-key-literal",
    "CAP-WK-056-allowed-hosts-wildcard",
    "CAP-WK-057-transport-security-off",
    "CAP-WK-058-password-hasher-md5-or-sha1",
    "CAP-WK-059-password-validation-off",
    "CAP-WK-060-drf-view-drops-authentication",
    "CAP-WK-061-authentication-middleware-missing",
    "CAP-WK-085-route-without-auth-guard",
    "CAP-WK-086-route-without-authz-check",
    "CAP-WK-025-generic-api-key",
    "CAP-WK-027-dockerfile-use-specific-tags",
    "CAP-WK-030-aws-ecs-no-plaintext-secrets",
    "CAP-WK-031-aws-ec2-no-public-ingress-acl",
    "CAP-WK-031-aws-ec2-no-public-ingress-sgr",
    "CAP-WK-039-aws-s3-no-public-access-with-acl",
    "CAP-WK-002-cargo-lockfile",
    "CAP-WK-002-go-mod",
    "CAP-WK-002-maven-pom",
    "CAP-WK-002-npm-lockfile",
    "CAP-WK-002-pnpm-lockfile",
    "CAP-WK-002-poetry-lockfile",
    "CAP-WK-002-yarn-lockfile",
    "CAP-WK-003-npm-lifecycle-script",
    "CAP-WK-003-npm-unpinned-range",
    "CAP-WK-014-express-session-httponly",
    "CAP-WK-015-errorhandler-unconditional",
    "CAP-WK-016-django-cors",
    "CAP-WK-016-fastify-cors",
    "CAP-WK-016-flask-cors",
    "CAP-WK-016-koa-cors",
    "CAP-WK-016-nestjs-cors",
    "CAP-WK-018-npm-insecure-lockfile-source",
    "CAP-WK-018-pypi-insecure-lockfile-source",
    "CAP-WK-019-npm-insecure-npmrc",
    "CAP-WK-020-pypi-insecure-index-url",
    "CAP-WK-021-pypi-install-hook",
    "CAP-WK-022-pypi-unpinned-range",
}
E3_PROVEN |= PHASE5_PROMOTED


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
        if cap_id in PHASE5_PROMOTED:
            coverage, exact = completed_fixture_evidence(url, cap, payload)
            verdict = coverage_verdict(payload, cap, coverage, kind)
            assert verdict != "unexplained", missing_record(cap_id)
            if verdict == "silent":
                note = non_exhaustive_note(payload, cap["tool_id"])
                assert note is not None
                assert_non_exhaustive_silence(url, payload, cap, note)
            else:
                assert reviewed_evidence(coverage), cap_id
            if kind == "positive":
                assert any(row["validation_state"] == "validated" and row["validation"]["evidence_level"] == "E3"
                           for row in exact), cap_id
            else:
                assert not exact, cap_id
    expected = "partial" if (cap_id, kind) in PARTIAL_BY_DESIGN else "completed"
    assert state == expected, "\n".join(payload.get("limitations") or [])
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
        assert not mine, f"{cap_id}: clean fixture produced {len(mine)} finding(s)"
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


#: Every check that declares a quiet tree, not only the promoted ones. A `fixed` tree holds the code the check used to
#: flag, corrected, and a `near_miss` tree holds code that looks like the pattern and is not it: both are the trees that
#: prove a check is quiet for the right reason, and until this list was widened only the fifteen promoted checks - thirty
#: cases - ran them (TX-086). A check with no such fixture is not in it, which is a fact about the record, not a filter.
#: The one check whose quiet tree is not quiet. Running them for every check found this, which is the point of TX-086:
#: it fires on its own near-miss tree, so a user who wrote code that only looks like the weakness is still told the
#: check found something. It is named here with the fact rather than dropped from the parametrization, and it is not
#: fixed by editing the fixture until the rule stops matching, which would hide the case behind a test that passes.
#: The definition it turns on - whether a placeholder under a credential name is a finding - is the weakness record's,
#: and the open question is in `docs/gaps.md`, which is where a reader who is not looking at this file will find it.
#: The two CAP-WK-039 cases this map also held were the fixture's rather than the rule's: both trees were missing the
#: public access block their own concept says the corrected form carries. The WK-039 observation they counted came from
#: the sibling rule AWS-0086, and the corrected trees no longer produce it. AWS-0092 reported nothing on either tree
#: before the correction or after it, and nothing is drawn from that silence. They are asserted quiet with the rest of
#: the quiet trees (ERR-19).
NOT_QUIET = {
    ("CAP-WK-030-dockerfile-do-not-pass-secrets", "near_miss"):
        "fires on `ENV API_TOKEN=abcd1234efgh5678`: the check keys on the name, so the placeholder is reported",
}
QUIET_CASES = [(cap_id, kind) for cap_id in sorted(REGISTRY.capabilities)
               for kind in ("fixed", "near_miss")
               if kind in REGISTRY.capabilities[cap_id].get("fixtures", {}) and (cap_id, kind) not in NOT_QUIET]


@pytest.mark.parametrize(("cap_id", "kind"), sorted(NOT_QUIET), ids=[f"{c}:{k}" for c, k in sorted(NOT_QUIET)])
def test_a_known_false_positive_is_still_the_one_we_recorded(pg_admin_url, tmp_path, cap_id, kind):
    """The quiet trees we do not assert as quiet, asserted the other way round (ERR-19, IMP-22).

    One case fires on a tree written to be clean for it: the WK-030 dockerfile near-miss, whose rule is an external
    one we do not own and whose weakness record reads a credential-named variable as the finding itself. Leaving it
    unasserted means that if the rule or the definition changes, nothing here notices and the note goes stale. So the
    expectation is written down: this tree still produces a finding for its own weakness. The day it stops, this test
    fails and the note and the rule digests get revisited, which is the point of recording a known defect rather than
    skipping it. The two WK-039 trees that used to be listed here were the fixture's defect and are corrected.
    """
    cap = REGISTRY.capabilities[cap_id]
    with _database(pg_admin_url) as url:
        state, payload = run_fixture(url, tmp_path, cap["fixtures"][kind])
    assert state == "completed", payload["limitations"]
    own = [row for row in payload["findings"] if row["weakness_id"] == cap["weakness_id"]]
    assert own, (f"{cap_id} {kind} no longer fires: the upstream rule may have been corrected, so "
                 f"{NOT_QUIET[(cap_id, kind)]} needs revisiting")


@pytest.mark.parametrize(("cap_id", "kind"), QUIET_CASES, ids=[f"{c}:{k}" for c, k in QUIET_CASES])
def test_a_quiet_tree_is_actually_reviewed(pg_admin_url, tmp_path, cap_id, kind):
    cap = REGISTRY.capabilities[cap_id]
    with _database(pg_admin_url) as url:
        state, payload = run_fixture(url, tmp_path, cap["fixtures"][kind])
        coverage, exact = completed_fixture_evidence(url, cap, payload)
        verdict = coverage_verdict(payload, cap, coverage, kind)
        assert verdict != "unexplained", missing_record(cap_id)
        if verdict == "silent":
            note = non_exhaustive_note(payload, cap["tool_id"])
            assert note is not None
            assert_non_exhaustive_silence(url, payload, cap, note)
        else:
            assert reviewed_evidence(coverage), cap_id
    assert state == "completed", payload["limitations"]
    assert not exact, cap_id
    assert not [row for row in payload["findings"] if row["weakness_id"] == cap["weakness_id"]], cap_id
