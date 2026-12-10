"""Every engine is under one contract: what it found adds up, and a tool that did not run says so.

Phase 5, step 0.2. The step fails if any producer can drop a result without saying so, so the tests here are the
arithmetic itself, one drop site at a time, and the row a tool that never ran leaves behind.
"""

from __future__ import annotations

import pytest

from tracex.deterministic.dispatch.adapters import ADAPTERS, adapt, not_run
from tracex.deterministic.dispatch.normalizers.contract import AccountingBroken, Exclusion, ToolOutput

SEMGREP = {"results": [
    {"check_id": "tracex.wk-001.session", "path": "/work/src/server.js", "start": {"line": 4}, "end": {"line": 4},
     "extra": {"metadata": {"weakness_id": "WK-001"}}}], "paths": {"scanned": ["/work/src/server.js"]}}
GITLEAKS = [{"RuleID": "aws-access-token", "File": "config.py", "StartLine": 7, "EndLine": 7}]
TRIVY = {"Results": [{"Target": "app.py", "Misconfigurations": [
    {"ID": "DS-0002", "Status": "FAIL", "CauseMetadata": {"StartLine": 42}},
    {"ID": "DS-0003", "Status": "PASS", "CauseMetadata": {"StartLine": 9}}]}]}
OSV = {"results": [
    {"source": {"path": "package-lock.json"}, "packages": [{"package": {"ecosystem": "npm", "name": "lodash",
                                                                        "version": "4.17.20"},
                                                            "vulnerabilities": [{"id": "CVE-1"}],
                                                            "groups": [{"ids": ["CVE-1"], "aliases": []}]}]},
    {"source": {"path": "node_modules/left-pad/package.json"}, "packages": [
        {"package": {"ecosystem": "npm", "name": "left-pad", "version": "1.0.0"}, "groups": [{"ids": ["CVE-2"]}]}]}]}
INTERNAL = {"results": [{"check_id": "tracex.wk-003", "path": "a.py", "start": 1, "end": 1}], "scanned": ["a.py"]}
FLOW = {"results": [{"check_id": "fc.python.shell-command-built-string", "path": "app.py", "start": 9, "end": 9}],
        "scanned": ["app.py"]}
TOOLS = {"semgrep": SEMGREP, "gitleaks": GITLEAKS, "trivy": TRIVY, "osv-scanner": OSV, "internal-checks": INTERNAL,
         "flow-checks": FLOW}


def test_every_registered_engine_has_an_adapter() -> None:
    # dockerfile-checks joined the engines in batch 4: the ADD and RUN readers are ours, and their results are
    # accounted for through the same adapter contract as every tool that came before them.
    assert set(ADAPTERS) == {"semgrep", "osv-scanner", "internal-checks", "gitleaks", "trivy", "flow-checks",
                            "dockerfile-checks"}


@pytest.mark.parametrize("tool_id", sorted(TOOLS))
def test_each_engine_accounts_for_every_result_it_reported(tool_id: str) -> None:
    """The tool's own count equals the observations plus the exclusions it declared, for every engine."""
    adapted = adapt(tool_id, TOOLS[tool_id], {"id": tool_id, "check_ids": {}}, target=".", tool_version="test")
    assert len(adapted.observations) + sum(e.count for e in adapted.exclusions) == adapted.output.reported


def test_a_result_dropped_without_a_reason_does_not_build() -> None:
    """The guard itself: two results in, one observation built and nothing declared, is a build failure."""
    with pytest.raises(AccountingBroken):
        ToolOutput(observations=[{"rule_id": "one"}], scanned=[], reported=2)


def test_an_exclusion_that_covers_nothing_does_not_build() -> None:
    with pytest.raises(AccountingBroken):
        Exclusion("vendored_copy", 0, "advisory groups in installed copies")


def test_a_vendored_copy_is_declared_rather_than_dropped() -> None:
    adapted = adapt("osv-scanner", OSV, {"id": "osv-scanner"}, target=".", tool_version="test")
    assert {e.reason: e.count for e in adapted.exclusions} == {"vendored_copy": 1}
    assert len(adapted.observations) == 1


def test_a_passing_check_is_counted_as_an_exclusion_not_as_a_finding() -> None:
    adapted = adapt("trivy", TRIVY, {"id": "trivy"}, target=".", tool_version="test")
    assert len(adapted.observations) == 1
    assert [(e.reason, e.count) for e in adapted.exclusions] == [("check_passed", 1)]


def test_an_engine_with_no_adapter_does_not_build() -> None:
    with pytest.raises(KeyError):
        adapt("a-tool-nobody-wrote", {}, {"id": "a-tool-nobody-wrote"}, target=".", tool_version="test")


def test_an_executed_run_writes_a_row_that_says_executed() -> None:
    row = adapt("semgrep", SEMGREP, {"id": "semgrep"}, target=".", tool_version="1.187.0").coverage()
    assert row["state"] == "executed" and row["reason_code"] is None
    assert row["tool_version"] == "1.187.0"


def test_a_tool_that_did_not_run_writes_failed_and_says_why() -> None:
    """A missing binary is failed, never an empty result a reader could take for a clean run."""
    row = not_run("semgrep", "1.187.0", ".", "tool_missing")
    assert row["state"] == "failed" and row["reason_code"] == "tool_missing"
    with pytest.raises(ValueError):
        not_run("semgrep", "1.187.0", ".", "")


def test_a_finding_with_no_line_span_resolves_to_its_file_instead_of_killing_the_run() -> None:
    """Trivy reports DS-0002 and DS-0026 with no cause lines at all, and a span of None used to end the whole run.

    A locator whose start and end are present and None is not a span: adjudication converted the None to a line number
    and raised, so a Dockerfile scan reporting the image user or a missing HEALTHCHECK produced no report at all. A
    finding with no span now carries its file and no line keys, resolves to the file, and is named without a line.
    """
    from tracex.deterministic.adjudicate import validation as adjudicate
    from tracex.deterministic.dispatch.normalizers.trivy import _trivy
    from tracex.modules.findings.identity import cluster_observations
    from tracex.modules.reviews.report_pdf import _location

    report = {"Results": [{"Target": "Dockerfile", "Type": "dockerfile", "Misconfigurations": [
        {"ID": "DS-0002", "Title": "Image user should not be 'root'", "Severity": "HIGH", "Status": "FAIL",
         "CauseMetadata": {"Provider": "Dockerfile", "Service": "general"}}]}]}
    (observation,) = _trivy(report, {"check_ids": {"DS-0002": "trivy.dockerfile-root-user"}}).observations

    assert observation["locator"] == {"path": "Dockerfile"}
    assert _location(observation["locator"]) == "Dockerfile"

    (cluster,) = cluster_observations([{**observation, "weakness_id": "WK-026"}], None)
    assert (cluster.start_line, cluster.end_line) == (0, 0)  # zero is the span a finding with no span carries

    subject = adjudicate.Subject("WK-026", tuple(cluster.observations), {"Dockerfile": 3},
                                 frozenset({"Dockerfile"}), frozenset())
    resolved = next(p for p in adjudicate.evaluate(subject).predicates if p.name == "locator_resolves")
    assert resolved.state == "pass", resolved.detail
