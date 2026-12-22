"""S1.1: the SARIF 2.1.0 renderer, from the stored report body and nothing else (REQ-029).

Every test here works on a body string, which is the whole point of the renderer: it has no connection, so no findings
row, coverage row or project row can reach it. The last test reads the module's own source and refuses an import that
could query, so a later change cannot quietly give it one.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tracex.infrastructure.render.sarif import document, level_of, render_body
from tracex.modules.reviews import report

MODULE = Path(__file__).resolve().parents[1] / "src" / "tracex" / "infrastructure" / "render" / "sarif" / "__init__.py"
REPORT_4 = Path(__file__).resolve().parent / "fixtures" / "sarif" / "report-4-body.json"


def _finding(finding_id="f1", weakness="WK-001", name="Cookie without Secure", severity="high", lines=(4, 4),
             path="app.js", **extra):
    locator = ({"path": path, "start_line": lines[0], "end_line": lines[1]} if lines else
               {"path": path, "package": "lodash", "version": "4.17.20", "ecosystem": "npm",
                "advisory_id": "GHSA-0000-0000-0000"})
    finding = {"finding_id": finding_id, "fingerprint": f"fp-{finding_id}", "weakness_id": weakness,
               "weakness_name": name, "validation_state": "needs_review", "locator": locator, "severity": severity,
               "priority": "P2", "confidence": "medium", "origin": "rule", "evidence": [],
               "suggested_resolution": "set the flag"}
    finding.update(extra)
    return finding


def _body(findings, *, status="completed", partial=False, limitations=()):
    """A real report body, with the findings and run state this test needs substituted into it.

    The base is the fixture the tree's own builder wrote (``fixtures/sarif/report-4-body.json``), not a document
    written here: a hand-built body labelled with a schema version the code no longer emits proves the renderer
    against a shape nobody publishes, and relabelling it would only hide that. Everything the renderer reads - the
    findings, the status, the partial flag, the limitations - is what this test varies; the rest is what the
    application actually writes.
    """
    base = json.loads(REPORT_4.read_text(encoding="utf-8"))
    base["findings"] = list(findings)
    base["status"] = status
    base["partial"] = partial
    base["limitations"] = list(limitations)
    return json.dumps(base, sort_keys=True, separators=(",", ":"))


def _run(sarif):
    assert sarif["version"] == "2.1.0" and sarif["$schema"].endswith("sarif-2.1.0.json")
    assert len(sarif["runs"]) == 1
    return sarif["runs"][0]


def test_rules_are_the_body_s_weaknesses_and_every_result_names_one():
    """Fails if a rule is invented, dropped, or a result is left without the rule it belongs to."""
    sarif = document(_body([_finding("f1", "WK-001"), _finding("f2", "WK-016", name="CORS any origin"),
                            _finding("f3", "WK-001")]))
    run = _run(sarif)
    rules = run["tool"]["driver"]["rules"]
    assert [r["id"] for r in rules] == ["WK-001", "WK-016"], "one rule per weakness, in the order the body names them"
    assert rules[1]["shortDescription"]["text"] == "CORS any origin"
    index = {r["id"]: i for i, r in enumerate(rules)}
    assert len(run["results"]) == 3
    for result in run["results"]:
        assert result["ruleId"] in index and result["ruleIndex"] == index[result["ruleId"]]


def test_a_result_carries_level_location_and_the_finding_s_own_fingerprint():
    """Fails if a level stops following the severity, a location loses its lines, or the fingerprint is dropped."""
    run = _run(document(_body([
        _finding("f1", severity="critical", lines=(4, 4)),
        _finding("f2", "WK-016", name="CORS", severity="medium", lines=(9, 11), path="routes/users.js"),
        _finding("f3", "WK-014", name="Debug", severity="low", lines=(1, 2)),
    ])))
    first, second, third = run["results"]
    assert [first["level"], second["level"], third["level"]] == ["error", "warning", "note"]
    assert first["locations"] == [{"physicalLocation": {"artifactLocation": {"uri": "app.js"},
                                                       "region": {"startLine": 4, "endLine": 4}}}]
    assert second["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "routes/users.js"
    assert second["locations"][0]["physicalLocation"]["region"] == {"startLine": 9, "endLine": 11}
    assert [r["partialFingerprints"] for r in (first, second, third)] == [
        {"tracexFinding/v1": "fp-f1"}, {"tracexFinding/v1": "fp-f2"}, {"tracexFinding/v1": "fp-f3"}]


@pytest.mark.parametrize("severity,level", [("critical", "error"), ("high", "error"), ("medium", "warning"),
                                            ("low", "note"), ("info", "note"), ("none", "none"),
                                            (None, "warning"), ("something-new", "warning")])
def test_the_level_mapping(severity, level):
    """An unknown severity is a warning rather than a note: a value this build does not know is not "informational"."""
    assert level_of(severity) == level


def test_a_dependency_finding_keeps_its_package_location_and_invents_no_lines():
    """A lockfile finding is a package version, not a line: the result names the lockfile and carries no region."""
    run = _run(document(_body([_finding("f1", "WK-002", name="Vulnerable dependency", severity="high", lines=None,
                                       path="package-lock.json")])))
    location = run["results"][0]["locations"][0]["physicalLocation"]
    assert location == {"artifactLocation": {"uri": "package-lock.json"}}
    assert "region" not in location
    assert "lodash 4.17.20" in run["results"][0]["message"]["text"]


def test_the_results_are_in_the_order_the_json_export_publishes():
    """The two exports of one body must be readable side by side: same findings, same sequence.

    The export orders findings by severity (``modules.reviews.report``); this renderer re-sorts the body the same way
    rather than inventing a third order. A change to either order fails here.
    """
    body = _body([_finding("f-low", severity="low"), _finding("f-critical", severity="critical"),
                  _finding("f-medium", "WK-016", name="CORS", severity="medium"), _finding("f-high", severity="high")])
    exported = [f["id"] for f in report.build_export(body, "digest")["findings"]]
    rendered = [r["properties"]["findingId"] for r in _run(document(body))["results"]]
    assert rendered == exported == ["f-critical", "f-high", "f-medium", "f-low"]


def test_the_invocation_carries_the_run_state_the_body_recorded():
    """A completed review is a successful execution; a partial one is not, and its limitations travel as notifications."""
    completed = _run(document(_body([], limitations=["one check did not run"])))["invocations"][0]
    # The instant comes from the body, not from a literal here: a hard-coded timestamp is an expectation the
    # fixture set, and it fails the moment the fixture is a body the tree actually writes.
    generated_at = json.loads(REPORT_4.read_text(encoding="utf-8"))["generated_at"]
    assert completed["executionSuccessful"] is True and completed["endTimeUtc"] == generated_at
    assert [n["message"]["text"] for n in completed["toolExecutionNotifications"]] == ["one check did not run"]
    assert completed["properties"]["status"] == "completed" and completed["properties"]["partial"] is False
    partial = _run(document(_body([], status="partial", partial=True)))["invocations"][0]
    assert partial["executionSuccessful"] is False and partial["properties"]["status"] == "partial"
    assert "toolExecutionNotifications" not in partial


def test_a_clean_review_renders_an_empty_result_set_rather_than_failing():
    run = _run(document(_body([])))
    assert run["results"] == [] and run["tool"]["driver"]["rules"] == []


def test_one_body_renders_to_the_same_bytes_every_time():
    """One serialisation: the bytes recorded for an export are the bytes served, so they cannot vary between calls."""
    body = _body([_finding("f1"), _finding("f2", "WK-016", name="CORS", severity="low")])
    assert render_body(body) == render_body(body)
    assert json.loads(render_body(body)) == document(body)


def test_the_renderer_imports_nothing_that_could_read_a_live_row():
    """The structural half of "it must not query findings": a module with no connection cannot read one.

    The renderer's only input is the body string, and this reads its own source to hold that: an import of the database
    layer, the review service or the catalog would be the first step of a query, and is refused here rather than
    trusted to a reviewer's eye.
    """
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "json", "typing"}, f"the renderer gained an import: {sorted(imported)}"
    source = MODULE.read_text(encoding="utf-8")
    for forbidden in ("sqlalchemy", "SELECT", "FROM findings", "execute("):
        assert forbidden not in source, f"the renderer now mentions {forbidden!r}"


def test_a_real_report_4_body_renders_the_same_findings_as_the_json_export():
    """The fixture here is a body the tree's own builder wrote, not one this test wrote by hand.

    A hand-built fixture labelled with a version the code no longer emits proves the renderer works on a shape
    nobody produces. This one is `projection.build_body` output at the current schema version, so the parity
    claim below is about a body the application can actually publish.
    """
    body = REPORT_4.read_text(encoding="utf-8")
    assert json.loads(body)["schema_version"] == "report-4", "the fixture must be the version the tree writes"
    run = _run(document(body))
    exported = report.build_export(body, "digest")["findings"]
    assert len(run["results"]) == len(exported) == 3
    assert [r["properties"]["findingId"] for r in run["results"]] == [f["id"] for f in exported]
    for result, finding in zip(run["results"], exported, strict=True):
        location = finding["location"]
        physical = result["locations"][0]["physicalLocation"]
        assert physical["artifactLocation"]["uri"] == location["path"]
        if "start_line" in location:
            assert physical["region"] == {"startLine": location["start_line"], "endLine": location["end_line"]}
        else:
            assert "region" not in physical, "a lockfile finding must not gain a line it does not have"
    invocation = run["invocations"][0]
    assert invocation["properties"]["schemaVersion"] == "report-4" and invocation["executionSuccessful"] is True
    assert [n["message"]["text"] for n in invocation["toolExecutionNotifications"]] == [
        "no model analysis: deterministic rules only"]
