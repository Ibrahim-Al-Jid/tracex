"""The PDF report: the stored body, laid out, and nothing else (TRX-05, ADR-029).

Two things are pinned here. The paper and the JSON come from one body, so the two can never disagree: the test renders
both from the same stored string and looks for the same limitations and the same findings in each. And a body written
before the run recorded names still renders: it shows the identifier it has, says the name was not recorded at scan
time, and never looks a name up, which is what keeps an old report a record of its own scan instead of a view of
today's database.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from tracex.infrastructure.render import pdf as report_pdf
from tracex.modules.reviews.report import ReportStorageUnsupported, build_export, load_report
from tracex.modules.reviews.snippets import attach_snippets

REPO = Path(__file__).resolve().parents[2]
LIMITATION = ("check CAP-WK-002-pypi-lockfile did not run: osv-scanner: "
              "OSV found no package versions in the selected dependency files. (exit 128)")


def _finding(**overrides: Any) -> dict[str, Any]:
    finding = {
        "finding_id": "7cad9c58-9c51-4808-9075-c02a45657ff3", "fingerprint": "f" * 64, "weakness_id": "WK-001",
        "validation_state": "validated", "locator": {"path": "app.js", "start_line": 4, "end_line": 4},
        "evidence_digest": "a" * 64, "merged_observations": 1, "severity": "medium", "confidence": "high",
        "priority": "P2", "exposure": "unknown", "asset_criticality": "unknown", "occurrence_id": "occ-1",
        "needs_review": False, "origin": "rule", "agent_notes": [], "lifecycle": "new",
        "validation": {"evidence_level": "E3", "method": "predicates", "policy_version": "validation-policy-2",
                       "predicates": [], "contradictions": []},
        "evidence": [{"id": "e1", "locator": {"path": "app.js", "start_line": 4, "end_line": 4},
                      "content_digest": "a" * 64, "source_kind": "tool_observation"}],
        "suggested_resolution": "Set the Secure flag on the session cookie.",
    }
    finding.update(overrides)
    return finding


def _snippet(**overrides: Any) -> dict[str, Any]:
    """A stored block as `snippets.as_body()` writes it: the window's lines, numbered, with their proof."""
    snippet = {
        "path": "src/app.js", "start_line": 40, "end_line": 44, "digest": "a" * 64, "masked_lines": 0,
        "verification": "digest_verified",
        "lines": [{"number": 40, "text": "const express = require('express')", "offending": False},
                  {"number": 41, "text": "const app = express()", "offending": False},
                  {"number": 42, "text": "app.use(session({ secret: 'x' }))", "offending": True},
                  {"number": 43, "text": "app.listen(3000)", "offending": False},
                  {"number": 44, "text": "module.exports = app", "offending": False}],
    }
    snippet.update(overrides)
    return snippet


def _body(**overrides: Any) -> dict[str, Any]:
    body = {
        "schema_version": "report-2", "run_id": "run-1", "scan_id": "11111111-2222-3333-4444-555555555555",
        "status": "partial", "generated_at": "2026-12-07T04:00:00+00:00", "snapshot_digest": "b" * 64,
        "artifact_version_id": "av-1",
        "project": {"id": "p-1", "name": "Payments service"},
        "asset": {"id": "a-1", "identifier": "acme/payments"},
        "scopes": [{"scope_id": "s-1", "asset_id": "a-1", "perspective": "source"}],
        "findings": [_finding(weakness_name="Session cookie without the Secure flag")],
        "coverage": {"counts": {"executed": 1, "skipped": 1},
                     "records": [{"check_id": "CAP-WK-001-express-session", "state": "executed", "reason": None,
                                  "eligible_count": 1, "reviewed_count": 1},
                                 {"check_id": "CAP-WK-002-pypi-lockfile", "state": "skipped",
                                  "reason": "OSV found no package versions in the selected dependency files.",
                                  "eligible_count": 1, "reviewed_count": 0}]},
        "not_applicable": [], "exclusions": [], "limitations": [LIMITATION],
        "comparison": {"previous_run_id": None, "new": 1, "persisting": 0, "reopened": 0,
                       "not_observed": [], "not_comparable": []},
        "code_index": {"parser_version": "tracex-lexer-1", "files": 1, "files_by_state": {"parsed": 1},
                       "symbols": 3, "routes": 0, "edges": 0, "unresolved_edges": {}, "external_modules": ["express"]},
        "manifest": {"id": "m-1", "schema_version": 1, "classifier_version": "rules-3",
                     "versions": {}, "budgets": {}, "config_digest": "c" * 64},
        "fallbacks": [],
        "model": {"connection_id": None, "provider": None, "calls": 0, "charged_tokens": 0, "stopped": False,
                  "models": []},
        "partial": True,
    }
    body.update(overrides)
    return body


def _pdf_text(pdf: bytes) -> str:
    """Every string the PDF draws, in order, joined with spaces.

    The content streams are uncompressed on purpose, so this is a real extraction and not a substring guess: a
    limitation that wrapped across two lines still reads as one string here. The pattern matches one Tj operand,
    including the backslash escapes the writer puts on parentheses and backslashes.
    """
    pattern = re.compile(rb"\(((?:[^()\\]|\\.)*)\) Tj")
    pieces = []
    for match in pattern.finditer(pdf):
        raw = match.group(1)
        raw = re.sub(rb"\\([()\\])", rb"\1", raw)
        pieces.append(raw.decode("latin-1"))
    return " ".join(pieces)


@pytest.mark.parametrize("legacy", [True, False])
def test_public_report_and_both_exports_withhold_sensitive_code(tmp_path: Path, legacy: bool) -> None:
    secret = "SYNTHETIC_" + "MULTILINE_FRAGMENT"
    finding = _finding()
    if legacy:
        finding.update(snippet=_snippet(lines=[{"number": 42, "text": secret, "offending": True}]), snippet_status="shown")
    else:
        source = f"-----BEGIN PRIVATE KEY-----\n{secret}\n-----END PRIVATE KEY-----\nvisible_example();\n"
        (tmp_path / "app.js").write_bytes(source.encode())
        finding.update(locator={"path": "app.js", "start_line": 2, "end_line": 2},
                       evidence_digest=hashlib.sha256(source.encode()).hexdigest())
        attach_snippets(tmp_path, [finding])
    stored = json.dumps(_body(findings=[finding]))
    stored_digest = hashlib.sha256(stored.encode()).hexdigest()
    conn = MagicMock()
    conn.execute.return_value.first.return_value.payload_ref = "inline:" + stored
    conn.execute.return_value.first.return_value.projection_digest = stored_digest
    body, digest = load_report(conn, "p", "r", "completed", audit_denied=MagicMock(), actor_id=None, target="review")
    exported = build_export(body, digest)
    assert secret not in body
    assert secret not in json.dumps(exported)
    assert secret not in _pdf_text(report_pdf.render_body(body))
    assert exported["report_digest"] == stored_digest
    assert exported["report_projection_digest"] == hashlib.sha256(body.encode()).hexdigest()
    if legacy:
        assert exported["report"]["findings"][0]["snippet_status"] == "redaction_unverified"
        assert exported["report_projection_digest"] != stored_digest
        assert "Older code blocks were withheld" in _pdf_text(report_pdf.render_body(body))
    else:
        assert "visible_example();" in body
        assert exported["report_projection_digest"] == stored_digest


def _pdf_pages(pdf: bytes) -> list[str]:
    """Each page's drawn text, in order, so a test can say which page something landed on.

    The writer emits one content stream per page, uncompressed, so the streams are the pages.
    """
    return [_pdf_text(chunk) for chunk in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.DOTALL)]


def _mono_ops(pdf: bytes) -> list[tuple[float, float, str]]:
    """Every string drawn in the monospace face: its x, its y and its text, in drawing order."""
    pattern = re.compile(rb"/F3 ([0-9.]+) Tf 1 0 0 1 ([0-9.]+) ([0-9.]+) Tm \(((?:[^()\\]|\\.)*)\) Tj")
    ops: list[tuple[float, float, str]] = []
    for _size, x, y, raw in pattern.findall(pdf):
        text = re.sub(rb"\\([()\\])", rb"\1", raw).decode("latin-1")
        ops.append((float(x), float(y), text))
    return ops


def _text(document: report_pdf.Document) -> str:
    """Every string the document draws, in reading order, joined with spaces.

    A limitation the renderer broke at its own clause marks still reads as the one stored string here, which is the
    point: the break is display only.
    """
    parts = [line.text for line in document.header]
    for section in document.sections:
        parts.append(section.title)
        parts.extend(line.text for line in section.lines)
        for table in section.tables:
            parts.extend(table.columns)
            for row in table.rows:
                parts.extend(row)
    return " ".join(parts)


# --- the body with the names the run recorded


def test_a_body_with_recorded_names_prints_them() -> None:
    text = _text(report_pdf.build_document(_body()))
    assert "Payments service" in text
    assert "acme/payments" in text
    assert "Session cookie without the Secure flag" in text
    assert report_pdf.NOT_RECORDED not in text


def test_a_failed_check_with_no_reason_on_the_page_fails_the_render() -> None:
    """The paper prints a count; if nothing on it says why, the render must fail rather than show the number alone."""
    body = _body()
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["a limitation that names nothing in particular"]
    with pytest.raises(ValueError, match="CAP-WK-001-express-session"):
        report_pdf.build_document(body)
    # An older body predates the guarantee and still renders.
    old = dict(body, schema_version="report-1")
    assert report_pdf.build_document(old).sections


@pytest.mark.parametrize("schema", ["report-2", "report-3", "report-4"])
def test_a_body_that_breaks_the_reason_guarantee_fails_the_render(schema: str) -> None:
    """Enforced: report-2 and later. A body that breaks the guarantee does not render."""
    body = _body()
    body["schema_version"] = schema
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["a limitation that names nothing in particular"]
    with pytest.raises(ValueError, match="CAP-WK-001-express-session"):
        report_pdf.build_document(body)


@pytest.mark.parametrize("schema", ["report-x", "", None])
def test_a_body_with_no_readable_schema_renders_and_says_the_guarantee_cannot_be_confirmed(schema: object) -> None:
    """Degraded, not fatal: a historical body nobody can open is worse than one that says what it cannot confirm, and a
    body that cannot say which schema it is does not get to claim it predates the guarantee."""
    body = _body()
    if schema is None:
        body.pop("schema_version", None)
    else:
        body["schema_version"] = schema
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["a limitation that names nothing in particular"]
    document = report_pdf.build_document(body)
    text = _text(document)
    assert "cannot be confirmed for it" in text
    assert "CAP-WK-001-express-session" in text


@pytest.mark.parametrize("schema", ["report-0", "report-1"])
def test_a_body_from_before_the_guarantee_renders_as_it_is(schema: str) -> None:
    """A body that says it predates the guarantee is not held to it, which is the only way an old report still renders."""
    body = _body()
    body["schema_version"] = schema
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["a limitation that names nothing in particular"]
    assert report_pdf.build_document(body).sections


def test_schema_version_reads_a_number_and_says_when_it_cannot() -> None:
    """The fail-closed pin: an unreadable schema is None, never a number that skips the guarantee."""
    assert report_pdf._schema_version({"schema_version": "report-3"}) == 3
    assert report_pdf._schema_version({"schema_version": "report-x"}) is None
    assert report_pdf._schema_version({}) is None


def test_the_reason_guarantee_is_enforced_degraded_or_skipped() -> None:
    """The three modes, named: enforced for report-2 and later, degraded when the schema cannot be read, skipped only
    for a body that says it predates the guarantee."""
    assert report_pdf._reason_guarantee({"schema_version": "report-3"}) == report_pdf.ENFORCE
    assert report_pdf._reason_guarantee({}) == report_pdf.DEGRADE
    assert report_pdf._reason_guarantee({"schema_version": "report-x"}) == report_pdf.DEGRADE
    assert report_pdf._reason_guarantee({"schema_version": "report-1"}) == report_pdf.SKIP


@pytest.mark.parametrize("schema", ["report-2", "report-3"])
def test_the_reason_guarantee_holds_for_every_schema_from_report_2(schema: str) -> None:
    """The guarantee is not one schema's: a body from report-2 or later that breaks it must fail to render."""
    body = _body()
    body["schema_version"] = schema
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["a limitation that names nothing in particular"]
    with pytest.raises(ValueError, match="CAP-WK-001-express-session"):
        report_pdf.build_document(body)


def test_a_report_3_body_with_the_reason_renders() -> None:
    body = _body()
    body["schema_version"] = "report-3"
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = list(body["limitations"]) + ["check CAP-WK-001-express-session did not run: semgrep: exit 1"]
    assert report_pdf.build_document(body).sections


def test_the_reason_a_failed_check_did_not_run_is_on_the_page() -> None:
    body = _body()
    body["coverage"]["records"].append({"check_id": "CAP-WK-001-express-session", "state": "failed",
                                        "reason": "semgrep: exit 1", "eligible_count": 1, "reviewed_count": 0})
    body["limitations"] = ["check CAP-WK-002-pypi-lockfile did not run: no lockfile",
                           "check CAP-WK-001-express-session did not run: semgrep: exit 1"]
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    assert "check CAP-WK-001-express-session did not run: semgrep: exit 1" in drawn


def test_the_exclusion_line_appears_only_when_something_was_excluded() -> None:
    body = _body()
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    assert not any("excluded from this run" in line.text for line in verdict.lines)

    body["exclusions"] = [{"path": f"vendor/pkg{n}.js", "reason": "vendored"} for n in range(6)]
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    line = next(line.text for line in verdict.lines if "excluded from this run" in line.text)
    assert line.startswith("6 paths were excluded from this run: vendor/pkg0.js, vendor/pkg1.js, vendor/pkg2.js")
    assert line.endswith("and 3 more.")
    # One line, never a table.
    assert "\n" not in line


def test_the_paper_carries_no_coverage_table_and_no_technical_identifiers() -> None:
    """Two pages carry the verdict and the findings; the app is the reference for per-check detail."""
    body = _body()
    document = report_pdf.build_document(body)
    titles = [s.title for s in document.sections]
    assert "Coverage" not in titles and "Exclusions" not in titles
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    for gone in ("Eligible", "Reviewed", "Snapshot digest", "Report schema", "Manifest:", "Code index"):
        assert gone not in drawn, gone
    assert report_pdf.CLOSING_LINE in drawn
    # The JSON still carries every coverage record: only the paper leaves it out.
    exported = build_export(json.dumps(body, sort_keys=True, separators=(",", ":")), "d" * 64)
    assert exported["report"]["coverage"]["records"] == body["coverage"]["records"]


def test_the_verdict_does_not_say_anything_twice() -> None:
    body = _body()
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 1, "failed": 2}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0].startswith("1 finding, worst severity")
    assert texts[1] == "Findings: 1 (medium 1); validation: validated 1"
    assert texts[2] == "Checks: 2 failed, 1 skipped, 19 not applicable"
    # The separate coverage sentence is gone: the checks line already carries those numbers.
    assert not any(text.startswith("Coverage:") for text in texts)


def test_a_partial_run_with_no_findings_leads_with_the_warning() -> None:
    """The boldest line on the page must not read clean when checks never ran. The test checks the order, not the words:
    a sentence that mentions the incompleteness at the end would pass a contains-test and still reassure."""
    body = _body()
    body["findings"] = []
    body["status"] = "partial"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 1, "failed": 2}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0].startswith("Incomplete:"), texts
    assert texts[0] == "Incomplete: no findings, but 2 checks failed and 1 was skipped."
    # Failed and skipped are different facts and both are named, and the line below does not repeat them.
    assert "failed" in texts[0] and "skipped" in texts[0]
    assert texts[1] == "The other 19 checks did not apply to this source."


def test_a_partial_run_with_a_finding_leads_with_the_warning_then_the_finding() -> None:
    body = _body()
    body["status"] = "partial"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 1, "failed": 2}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0].startswith("Incomplete: 1 finding, worst severity"), texts
    assert texts[0] == ("Incomplete: 1 finding, worst severity medium, first in app.js:4, and 2 checks failed "
                        "and 1 was skipped.")
    assert texts[1] == "Findings: 1 (medium 1); validation: validated 1"
    assert texts[2] == "The other 19 checks did not apply to this source."


def test_a_finding_is_the_subject_and_the_skipped_checks_keep_their_own_noun() -> None:
    """With a finding as the subject, "and 3 were skipped" has nothing to attach to: the noun has to be there."""
    body = _body()
    body["status"] = "partial"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 7, "skipped": 3, "failed": 0}
    texts = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Verdict").lines]
    assert texts[0] == ("Incomplete: 1 finding, worst severity medium, first in app.js:4, and 3 checks were skipped.")


def test_a_completed_run_with_no_findings_reads_as_clean_and_says_nothing_about_incompleteness() -> None:
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 0, "failed": 0}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0] == "No findings in 3 checks."
    assert not any("Incomplete" in text for text in texts), texts


def test_a_partial_run_that_names_no_failed_or_skipped_check_still_says_it_did_not_finish() -> None:
    body = _body()
    body["findings"] = []
    body["status"] = "partial"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 0, "failed": 0}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0] == "Incomplete: no findings, but the scan did not finish."
    assert texts[1] == "19 checks did not apply to this source."


def test_a_report_with_no_findings_does_not_count_them_twice() -> None:
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 1, "failed": 2}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    texts = [line.text for line in verdict.lines]
    assert texts[0] == "No findings in 3 checks."
    assert texts[1] == "Checks: 2 failed, 1 skipped, 19 not applicable"
    assert not any(text.startswith("Findings:") for text in texts), texts


def test_one_state_left_becomes_a_sentence_and_two_stay_a_label() -> None:
    one = _body()
    one["findings"] = []
    one["status"] = "completed"
    one["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 0, "failed": 0}
    texts = [line.text for line in next(s for s in report_pdf.build_document(one).sections
                                        if s.title == "Verdict").lines]
    assert texts[1] == "19 checks did not apply to this source."

    two = _body()
    two["findings"] = []
    two["status"] = "completed"
    two["coverage"]["counts"] = {"executed": 3, "not_applicable": 0, "skipped": 1, "failed": 2}
    texts = [line.text for line in next(s for s in report_pdf.build_document(two).sections
                                        if s.title == "Verdict").lines]
    assert texts[1] == "Checks: 2 failed, 1 skipped"


def test_a_single_check_does_not_say_checks() -> None:
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 1, "skipped": 0, "failed": 0}
    texts = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                        if s.title == "Verdict").lines]
    assert texts[1] == "1 check did not apply to this source."


def test_a_limitation_that_names_a_check_from_this_run_comes_before_the_standing_ones() -> None:
    stored = ["risk is a rule-based policy", "check CAP-WK-001-express-session did not run"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001-express-session", "state": "failed"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines[0] == "1. check CAP-WK-001-express-session did not run"
    assert lines[1] == ""
    assert lines[2] == "Standing limitations"
    assert lines[3] == "risk is a rule-based policy"


def test_a_report_whose_only_run_limitation_is_last_still_opens_the_list_at_one() -> None:
    """A real scan: three standing lines, then the skipped dependency check, and the section opened with "4.".

    The number a reader sees has to resolve on the page. The stored position of the check line is 4, and there is no
    1, 2 or 3 above it in the section, so the section numbers its own items instead.
    """
    stored = ["no model analysis: deterministic rules only",
              "risk is a rule-based policy",
              "exploit signals come from pinned snapshots",
              "check CAP-WK-002-npm-lockfile skipped: no supported lockfile found"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "CAP-WK-002-npm-lockfile", "state": "skipped"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert " ".join(lines[:2]) == "1. check CAP-WK-002-npm-lockfile skipped: no supported lockfile found", lines
    assert lines[2] == "" and lines[3] == "Standing limitations"


def test_all_standing_limitations_print_no_numbers_anywhere() -> None:
    body = _body(limitations=["risk is a rule-based policy", "exploit signals come from pinned snapshots"])
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001-express-session", "state": "executed"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines == ["Standing limitations", "risk is a rule-based policy",
                     "exploit signals come from pinned snapshots"]
    assert not any(text[:1].isdigit() for text in lines), lines


def test_all_this_scan_limitations_print_a_numbered_list_with_no_sub_heading() -> None:
    body = _body(limitations=["check CAP-WK-001-express-session did not run",
                              "check CAP-WK-002-npm-lockfile was skipped"])
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001-express-session", "state": "failed"},
                                   {"check_id": "CAP-WK-002-npm-lockfile", "state": "skipped"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines == ["1. check CAP-WK-001-express-session did not run",
                     "2. check CAP-WK-002-npm-lockfile was skipped"]
    assert "Standing limitations" not in lines


def test_a_shorter_check_id_inside_a_longer_one_is_not_a_match() -> None:
    """The match is the whole token: CAP-WK-001 is not named by a line about CAP-WK-0010."""
    body = _body(limitations=["check CAP-WK-0010-express-session did not run"])
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001", "state": "failed"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines == ["Standing limitations", "check CAP-WK-0010-express-session did not run"]


def test_a_qualified_coverage_id_matches_the_bare_name_in_the_limitation() -> None:
    """The coverage id is agent:AGT-002 and the limitation says AGT-002; that is the same check, so it is this-scan."""
    stored = ["risk is a rule-based policy",
              "check agent:AGT-002 was not reviewed: no_supported_input"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "agent:AGT-002", "state": "skipped"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines[0].startswith("1. check agent:AGT-002 was not reviewed")
    assert "no_supported_input" in " ".join(lines[:lines.index("Standing limitations")])
    assert lines[-1] == "risk is a rule-based policy"


def test_the_bare_name_matches_regardless_of_case() -> None:
    body = _body(limitations=["risk is a rule-based policy", "check agt-002 was not reviewed"])
    body["coverage"]["records"] = [{"check_id": "agent:AGT-002", "state": "executed"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines[0] == "1. check agt-002 was not reviewed"
    assert lines[-1] == "risk is a rule-based policy"


def test_a_coverage_id_ending_in_a_number_does_not_match_a_number_in_the_text() -> None:
    """A tail too short or too numeric to be an identifier is not a token: "(exit 1)" must not promote a standing line."""
    stored = ["risk is a rule-based policy", "a tool that exits non-zero is left unread (exit 1)"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "agent:1", "state": "executed"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    assert lines[0] == "Standing limitations"
    assert not any(text[:1].isdigit() for text in lines), lines
    assert "a tool that exits non-zero is left unread (exit 1)" in " ".join(lines)


def test_the_split_loses_nothing_and_numbers_the_run_limitations_from_one() -> None:
    """Both groups together are the stored list, and the run's limitations are numbered by where the section prints them."""
    stored = ["risk is a rule-based policy",
              "check CAP-WK-001-express-session did not run",
              "no model analysis, deterministic rules only",
              "check CAP-WK-002-npm-lockfile was skipped",
              "exploit signals come from pinned snapshots"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001-express-session", "state": "failed"},
                                   {"check_id": "CAP-WK-002-npm-lockfile", "state": "skipped"}]
    lines = [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Limitations").lines]
    numbered = [text for text in lines if text[:1].isdigit()]
    standing = [text for text in lines if text and not text[:1].isdigit() and text != "Standing limitations"]
    # The first run limitation on the page is 1, whatever position it holds in the body, and the numbers run
    # consecutively down the section. A section that opens with the body position (2 and 4 here) is the defect this
    # test is here for: those numbers resolve to nothing a reader can see.
    assert [int(text.split(". ", 1)[0]) for text in numbered] == [1, 2]
    # The standing lines are matched as a multiset, because they carry no number to place them by.
    assert sorted(standing) == sorted(["risk is a rule-based policy",
                                       "no model analysis, deterministic rules only",
                                       "exploit signals come from pinned snapshots"])
    # Together the two groups are the stored list: nothing dropped, nothing doubled, and the order is the body's.
    assert [text.split(". ", 1)[1] for text in numbered] == [stored[1], stored[3]]
    assert sorted([text.split(". ", 1)[1] for text in numbered] + standing) == sorted(stored)
    assert numbered == ["1. check CAP-WK-001-express-session did not run",
                        "2. check CAP-WK-002-npm-lockfile was skipped"]


def test_the_closing_line_is_its_own_element_and_not_a_limitation() -> None:
    """Structure, not spacing: the standing group holds exactly the standing limitations, and the closing line is a
    separate element after that section. A spacing assertion would go red for reasons that have nothing to do with it."""
    stored = ["risk is a rule-based policy", "exploit signals come from pinned snapshots"]
    body = _body(limitations=stored)
    body["coverage"]["records"] = [{"check_id": "CAP-WK-001-express-session", "state": "executed"}]
    document = report_pdf.build_document(body)
    limitations = next(s for s in document.sections if s.title == "Limitations")
    items = [line.text for line in limitations.lines if line.text]
    assert items == ["Standing limitations", *stored], items
    assert report_pdf.CLOSING_LINE not in items
    assert document.sections[-1].title == ""
    assert report_pdf.CLOSING_LINE in [line.text for line in document.sections[-1].lines]


def test_the_page_never_shows_a_state_name_with_an_underscore() -> None:
    body = _body()
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 19, "skipped": 1, "failed": 2}
    body["limitations"] = ["check CAP-WK-002-pypi-lockfile skipped: no lockfile"]
    body["coverage"]["records"] = [{"check_id": "CAP-WK-002-pypi-lockfile", "state": "skipped",
                                    "reason": "no lockfile", "eligible_count": 1, "reviewed_count": 0}]
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    assert "not_applicable" not in drawn
    assert "did not apply to this source" in drawn


# --- the body an older run published, which has no names


def test_a_body_without_names_prints_the_ids_and_says_the_name_was_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    # A lookup would be a bug, so any attempt to reach the registry fails the test rather than quietly succeeding.
    from tracex.deterministic import catalog as registry_module

    def _no_lookup() -> None:
        raise AssertionError("the PDF renderer must not read the registry")

    monkeypatch.setattr(registry_module, "load_registry", _no_lookup)
    body = _body()
    body.pop("project")
    body.pop("asset")
    body["findings"] = [_finding()]  # no weakness_name
    document = report_pdf.build_document(body)

    text = _text(document)
    # The project id was never in the body, only the scan, so the line says the name was not recorded and stops there.
    assert "project name not recorded at scan time" in text
    assert "a-1 (asset name not recorded at scan time)" in text
    assert "WK-001 (weakness name not recorded at scan time)" in text
    # The name the registry would give it today must not appear: the page shows the scan, not the database.
    registered = json.loads((REPO / "catalog" / "weaknesses" / "WK-001.json").read_text())["name"]
    assert registered not in text


def test_an_old_body_without_the_new_blocks_still_renders() -> None:
    body = _body()
    for key in ("project", "asset", "code_index", "manifest", "model", "comparison"):
        body.pop(key, None)
    document = report_pdf.build_document(body)
    assert document.sections and document.header


# --- one body, two renderings


def test_the_pdf_and_the_json_come_from_one_body() -> None:
    body = _body()
    stored = json.dumps(body, sort_keys=True, separators=(",", ":"))
    exported = build_export(stored, "d" * 64)
    pdf = report_pdf.render_body(stored)

    assert exported["report"] == body
    drawn = _pdf_text(pdf)
    for limitation in exported["report"]["limitations"]:
        assert limitation in _text(report_pdf.build_document(body))
        assert limitation in drawn
    for finding in exported["report"]["findings"]:
        assert finding["finding_id"][:8] in drawn


def test_the_file_is_a_pdf_with_a_header_and_page_numbers() -> None:
    pdf = report_pdf.render_body(json.dumps(_body()))
    assert pdf.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf
    assert b"Project: Payments service" in pdf
    assert b"Page 1 of 1" in pdf


def test_accented_letters_and_typographic_punctuation_are_drawn() -> None:
    """The fonts declare WinAnsiEncoding, so a character that encoding has is written as its byte, not as `?`."""
    body = _body(project={"id": "p-1", "name": "Café — “Le Jardin”…"})
    pdf = report_pdf.render_body(json.dumps(body))
    assert b"Caf\xe9" in pdf  # é
    assert b"\x97" in pdf  # the em dash
    assert b"\x93" in pdf and b"\x94" in pdf  # the curly quotes
    assert b"\x85" in pdf  # the ellipsis
    assert b"Caf?" not in pdf
    # A script the base-14 fonts have no glyphs for still has no glyph: drawing it needs an embedded font, and until
    # then the character is a marker rather than every accented letter in the document being one.
    assert b"???" in report_pdf.render_body(json.dumps(_body(project={"id": "p-1", "name": "مشروع"})))


def test_the_file_name_is_the_project_the_day_and_a_number_when_needed() -> None:
    body = _body()
    assert report_pdf.file_name(body, 1) == "TraceX-payments-service-2026-12-07.pdf"
    assert report_pdf.file_name(body, 2) == "TraceX-payments-service-2026-12-07-2.pdf"
    assert report_pdf.file_name(body, 3) == "TraceX-payments-service-2026-12-07-3.pdf"


def test_the_file_name_falls_back_without_borrowing_a_name() -> None:
    body = _body()
    body.pop("project")
    assert report_pdf.file_name(body, 1) == "TraceX-acme-payments-2026-12-07.pdf"
    body.pop("asset")
    # The scan id identifies the report when neither name can carry a file name. A project named in Arabic used to
    # fall through both and download as the same "report" every other non-Latin project downloads as.
    assert report_pdf.file_name(body, 1) == "TraceX-11111111-2222-3333-4444-555555555555-2026-12-07.pdf"
    body.pop("scan_id")
    assert report_pdf.file_name(body, 1) == "TraceX-run-1-2026-12-07.pdf"
    body.pop("run_id")
    assert report_pdf.file_name(body, 1) == "TraceX-report-2026-12-07.pdf"
    body.pop("generated_at")
    assert report_pdf.file_name(body, 1) == "TraceX-report-undated.pdf"


def test_a_name_the_slug_cannot_carry_falls_through_to_the_identifier() -> None:
    """A project named in Arabic downloads as the identifier it was scanned under, not as the word "report"."""
    body = _body(project={"id": "p-1", "name": "مشروع تريس اكس"})
    assert report_pdf.file_name(body, 1) == "TraceX-acme-payments-2026-12-07.pdf"


def test_the_footer_names_the_project_and_carries_no_format_id() -> None:
    document = report_pdf.build_document(_body())
    assert document.footer_left == "TraceX scan report, Payments service"
    assert "report-2" not in document.footer_left


def test_the_footer_keeps_to_the_report_name_when_no_name_was_recorded() -> None:
    body = _body()
    body.pop("project")
    assert report_pdf.build_document(body).footer_left == "TraceX scan report"


def test_a_long_limitation_is_broken_for_display_without_changing_the_string() -> None:
    text = ("risk is a rule-based policy: severity comes from the reviewed record, plus signals from a pinned "
            "snapshot; no CVSS vector is produced, and exposure is a declaration the owner makes")
    body = _body(limitations=[text])
    body["coverage"] = {"counts": {"executed": 1}, "records": []}
    section = next(s for s in report_pdf.build_document(body).sections if s.title == "Limitations")
    drawn = [line.text for line in section.lines if line.text != "Standing limitations"]
    assert len(drawn) > 1
    # A standing limitation carries no number, so the lines joined by single spaces are the stored string exactly.
    pieces = [drawn[0], *drawn[1:]]
    assert " ".join(pieces) == text
    assert text in _pdf_text(report_pdf.render_body(json.dumps(body)))


def test_a_clause_break_inside_a_parenthesis_is_not_taken() -> None:
    text = ("exploit signals: CISA KEV (CC0 1.0) and FIRST EPSS (published free of charge, attribution requested; "
            "no formal licence text exists as of 2026-12-02) from pinned snapshots")
    body = _body(limitations=[text])
    body["coverage"] = {"counts": {"executed": 1}, "records": []}
    section = next(s for s in report_pdf.build_document(body).sections if s.title == "Limitations")
    drawn = [line.text for line in section.lines if line.text != "Standing limitations"]
    pieces = [drawn[0], *drawn[1:]]
    # Still verbatim.
    assert " ".join(pieces) == text
    # The semicolon inside the parenthesis is not a break point, and no piece opens a bracket it does not close.
    assert all(not piece.endswith("requested;") for piece in pieces)
    assert all(piece.count("(") == piece.count(")") for piece in pieces)
    assert text in _pdf_text(report_pdf.render_body(json.dumps(body)))


def test_a_table_that_runs_over_repeats_its_headings_on_the_next_page() -> None:
    """A reader on page 2 must be able to tell what the columns are."""
    findings = [_finding(finding_id=f"{n:08d}-1111-2222-3333-444455556666", weakness_id=f"WK-{n:03d}",
                         weakness_name=f"Weakness {n}") for n in range(1, 41)]
    body = _body(findings=findings)
    body["coverage"] = {"counts": {"executed": 1}, "records": []}
    pdf = report_pdf.render_body(json.dumps(body))
    drawn = _pdf_text(pdf)
    assert "Page 2 of" in drawn
    assert drawn.count("Confidence") >= 2, "the findings headings must appear on the page the table continues onto"


def test_a_long_body_breaks_into_pages_without_losing_a_limitation() -> None:
    body = _body(limitations=[f"limitation {n}: " + "detail " * 12 for n in range(1, 61)])
    body["coverage"] = {"counts": {"executed": 1}, "records": []}
    pdf = report_pdf.render_body(json.dumps(body))
    drawn = _pdf_text(pdf)
    assert "Page 2 of" in drawn or "Page 3 of" in drawn
    for n in range(1, 61):
        assert f"limitation {n}:" in drawn


# --- a clean scan says what was looked at


def _verdict(body: dict[str, Any]) -> list[str]:
    return [line.text for line in next(s for s in report_pdf.build_document(body).sections
                                       if s.title == "Verdict").lines]


def test_a_clean_scan_says_how_many_checks_ran() -> None:
    """A forwarded clean report has to be able to tell twelve checks that passed from nothing having run at all."""
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 12, "not_applicable": 7}
    assert _verdict(body)[0] == "No findings in 12 checks."


def test_a_clean_scan_with_one_check_does_not_say_checks() -> None:
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"executed": 1, "not_applicable": 18}
    assert _verdict(body)[0] == "No findings in 1 check."


def test_a_clean_scan_with_no_executed_count_claims_only_what_the_body_says() -> None:
    """The count is data from the body. A body that carries none gets the plain line rather than a number the renderer
    worked out for itself from something else on the page."""
    body = _body()
    body["findings"] = []
    body["status"] = "completed"
    body["coverage"]["counts"] = {"not_applicable": 19}
    assert _verdict(body)[0] == "No findings."


def test_a_partial_clean_run_still_leads_with_incomplete() -> None:
    """The incompleteness is the headline, not the count: a reader must not read a run that did not finish as clean."""
    body = _body()
    body["findings"] = []
    body["status"] = "partial"
    body["coverage"]["counts"] = {"executed": 11, "skipped": 1}
    texts = _verdict(body)
    assert texts[0] == "Incomplete: no findings, but 1 check was skipped."
    assert not any("No findings in" in text for text in texts), texts


# --- the code block a finding carries

CODE_LIMITATION = ("code blocks: 1 finding(s) show no block (size_cap); a block is shown only when the code still "
                   "matches the digest recorded for that file at scan time")


def _detail(body: dict[str, Any]) -> list[report_pdf.Line]:
    return list(next(s for s in report_pdf.build_document(body).sections if s.title == "Finding detail").lines)


def _with_block(**snippet_overrides: Any) -> dict[str, Any]:
    body = _body(schema_version="report-3")
    body["findings"] = [_finding(snippet=_snippet(**snippet_overrides), snippet_status="shown")]
    return body


def test_a_report_3_body_with_a_block_renders_numbered_lines_and_the_offending_marker() -> None:
    body = _with_block()
    lines = _detail(body)
    lead = next(line.text for line in lines if line.text.startswith("Code:"))
    assert lead == "Code: src/app.js lines 40-44 digest-verified against the scan"
    code = [line for line in lines if line.mono]
    # One stored line per line of the page, in the order the body holds them, each carrying its number in the file.
    assert [line.text for line in code] == [stored["text"] for stored in _snippet()["lines"]]
    assert [line.gutter for line in code] == ["  40", "  41", "> 42", "  43", "  44"]
    # The block ends the finding's detail: it comes after the resolution, not before it.
    texts = [line.text for line in lines]
    assert texts.index(lead) > next(n for n, text in enumerate(texts) if text.startswith("Resolution:"))
    # And it is drawn in the monospace face: the gutter and the code, nothing else.
    drawn = _mono_ops(report_pdf.render_body(json.dumps(body)))
    assert [text for _x, _y, text in drawn] == [
        "  40", "const express = require('express')",
        "  41", "const app = express()",
        "> 42", "app.use(session({ secret: 'x' }))",
        "  43", "app.listen(3000)",
        "  44", "module.exports = app",
    ]
    # Every number sits at the left margin and every line of code starts at one x, which is what lines the block up.
    assert {x for x, _y, _text in drawn[0::2]} == {report_pdf.MARGIN}
    assert len({x for x, _y, _text in drawn[1::2]}) == 1
    assert drawn[1][0] > report_pdf.MARGIN


@pytest.mark.parametrize("status", ["size_cap", "digest_mismatch", "file_missing", "not_text", "outside_snapshot",
                                    "no_line_locator"])
def test_a_finding_with_no_block_prints_no_code_section(status: str) -> None:
    body = _body(schema_version="report-3", limitations=[LIMITATION, CODE_LIMITATION])
    body["findings"] = [_finding(snippet=None, snippet_status=status)]
    lines = _detail(body)
    assert not any(line.text.startswith("Code:") for line in lines)
    assert not any(line.mono for line in lines)
    # The reason is counted in the Limitations, once, and never spelled under the finding as well.
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    assert drawn.count(status) == (1 if status in CODE_LIMITATION else 0)


def test_a_block_with_no_stored_lines_prints_no_code_section() -> None:
    body = _with_block(lines=[])
    lines = _detail(body)
    assert not any(line.text.startswith("Code:") for line in lines)


def test_a_block_the_body_does_not_call_verified_is_not_printed() -> None:
    """The page's words for a block are "digest-verified against the scan". A block carrying any other state cannot be
    printed under those words, and nothing is marked as unverified instead: such a block is dropped before the body is
    stored, so there is nothing on the page to mark."""
    body = _with_block(verification="digest_mismatch")
    lines = _detail(body)
    assert not any(line.text.startswith("Code:") for line in lines)
    assert not any(line.mono for line in lines)
    assert "digest-verified" not in _pdf_text(report_pdf.render_body(json.dumps(body)))


def test_the_block_does_not_repeat_the_digest_the_evidence_line_already_prints() -> None:
    body = _with_block()
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    # The Evidence line prints the first twelve characters of the digest once; the block prints none of it.
    assert drawn.count("a" * 12) == 1
    assert "a" * 64 not in drawn


def test_a_masked_line_is_stated_once_below_the_block() -> None:
    body = _with_block(masked_lines=1)
    lines = _detail(body)
    note = next(line for line in lines if line.text == "1 line masked")
    # A note, not code: it is set in the prose face so it cannot be read as a line of the file.
    assert note.mono is False
    assert note.indent > 0


def test_more_than_one_masked_line_says_lines() -> None:
    assert "3 lines masked" in [line.text for line in _detail(_with_block(masked_lines=3))]


def test_the_code_block_accounting_limitation_prints_verbatim() -> None:
    body = _body(schema_version="report-3", limitations=[LIMITATION, CODE_LIMITATION])
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    assert CODE_LIMITATION in drawn


def test_a_report_2_body_with_no_snippet_key_renders_with_no_code_section() -> None:
    body = _body()
    assert "snippet" not in body["findings"][0]
    lines = _detail(body)
    assert not any(line.text.startswith("Code:") for line in lines)
    assert "Code:" not in _pdf_text(report_pdf.render_body(json.dumps(body)))


def test_a_long_code_line_wraps_under_its_own_text_and_keeps_its_number_once() -> None:
    """Mono wrapping is measured in Courier's 0.6 em, and the continuation starts where the code starts, not at the
    margin: a wrapped line has to read as one line of the file, not as two."""
    long_line = "const configuration = {" + "x" * 300 + "}"
    body = _with_block(start_line=7, end_line=7,
                       lines=[{"number": 7, "text": long_line, "offending": True}])
    drawn = _mono_ops(report_pdf.render_body(json.dumps(body)))
    gutters = [text for x, _y, text in drawn if x == report_pdf.MARGIN]
    assert gutters == ["> 7"]
    pieces = [text for x, _y, text in drawn if x != report_pdf.MARGIN]
    assert len(pieces) > 1
    assert "".join(pieces) == long_line
    # The limit is the content width less the gutter, divided by 0.6 em, and every piece is inside it.
    gutter_width = 4 * report_pdf.CODE_SIZE * report_pdf.MONO_CHAR_WIDTH
    limit = int((report_pdf.CONTENT_WIDTH - gutter_width) / (report_pdf.CODE_SIZE * report_pdf.MONO_CHAR_WIDTH))
    assert all(len(piece) <= limit for piece in pieces)
    # Every piece, the first one included, starts at the same x: the gutter holds the number, the code holds the column.
    assert {x for x, _y, _text in drawn} == {report_pdf.MARGIN, report_pdf.MARGIN + gutter_width}


def test_a_tab_in_a_code_line_is_drawn_as_spaces_and_not_a_question_mark() -> None:
    body = _with_block(start_line=1, end_line=1,
                       lines=[{"number": 1, "text": "if (ready) {\n\treturn 1", "offending": True}])
    assert [line.text for line in _detail(body) if line.mono] == ["if (ready) {\n    return 1"]


def test_a_code_block_moves_to_the_next_page_whole() -> None:
    """A block is one element. Its lead line on one page and the code it names on the next is worse than a gap."""
    findings = [_finding(finding_id=f"{n:08d}-1111-2222-3333-444455556666", weakness_id=f"WK-{n:03d}",
                         weakness_name=f"Weakness {n}", snippet=_snippet(path=f"src/app{n}.js"),
                         snippet_status="shown") for n in range(1, 31)]
    body = _body(findings=findings, schema_version="report-3")
    body["coverage"] = {"counts": {"executed": 1}, "records": []}
    pages = _pdf_pages(report_pdf.render_body(json.dumps(body)))
    assert len(pages) >= 3
    for n in range(1, 31):
        holding = [number for number, text in enumerate(pages) if f"Code: src/app{n}.js" in text]
        assert len(holding) == 1, (n, holding)
        page = pages[holding[0]]
        for stored in _snippet()["lines"]:
            assert stored["text"] in page, (n, stored["number"])


def test_a_body_stored_under_an_object_key_is_refused_by_name_and_not_called_tampered() -> None:
    """A report body this build cannot read is its own answer, not an integrity failure.

    Every report this build writes holds its body inline. A row naming an object instead comes from a build that kept
    the body elsewhere, and the integrity branch answered 500 for it - which tells the reader their report was tampered
    with, audits the wrong thing, and leaves whoever reads the log looking for an attack that did not happen.
    """
    from tracex.api.errors import status_for

    conn = MagicMock()
    conn.execute.return_value.first.return_value.payload_ref = "projects/p/runs/reports/abc.json"
    conn.execute.return_value.first.return_value.projection_digest = "0" * 64
    audit_denied = MagicMock()

    with pytest.raises(ReportStorageUnsupported):
        load_report(conn, "p", "r", "completed", audit_denied=audit_denied, actor_id=None, target="review")

    audit_denied.assert_called_once_with("report.storage_unsupported", None, "review")
    assert status_for(ReportStorageUnsupported()) == 409
