"""The PDF report: the stored body, laid out, and nothing else (TRX-05, ADR-029).

Two things are pinned here. The paper and the JSON come from one body, so the two can never disagree: the test renders
both from the same stored string and looks for the same limitations and the same findings in each. And a body written
before the run recorded names still renders: it shows the identifier it has, says the name was not recorded at scan
time, and never looks a name up, which is what keeps an old report a record of its own scan instead of a view of
today's database.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tracex.modules.reviews import report_pdf
from tracex.modules.reviews.report import build_export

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


def test_the_coverage_table_is_printed_in_full() -> None:
    body = _body()
    document = report_pdf.build_document(body)
    coverage = next(s for s in document.sections if s.title == "Coverage")
    assert len(coverage.tables[0].rows) == len(body["coverage"]["records"])


def test_the_verdict_names_skipped_and_not_applicable_separately() -> None:
    body = _body()
    body["coverage"]["counts"] = {"executed": 3, "not_applicable": 7, "skipped": 3}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    sentence = next(line.text for line in verdict.lines if line.text.startswith("Coverage:"))
    assert "3 skipped" in sentence
    assert "7 not applicable" in sentence
    assert "See Coverage" in sentence
    # The old wording counted only the skipped checks, so a reader saw 3 next to "not_applicable 7" and had to guess.
    assert "did not run" not in sentence


def test_every_registered_check_ran_says_so_when_they_all_did() -> None:
    body = _body(status="completed", partial=False)
    body["coverage"] = {"counts": {"executed": 1},
                        "records": [{"check_id": "CAP-WK-001-express-session", "state": "executed", "reason": None,
                                     "eligible_count": 1, "reviewed_count": 1}]}
    verdict = next(s for s in report_pdf.build_document(body).sections if s.title == "Verdict")
    assert any("every registered check ran on this source" in line.text for line in verdict.lines)


# --- the body an older run published, which has no names


def test_a_body_without_names_prints_the_ids_and_says_the_name_was_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    # A lookup would be a bug, so any attempt to reach the registry fails the test rather than quietly succeeding.
    from tracex.intelligence.tools import registry as registry_module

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
    registered = json.loads((REPO / "engine" / "weaknesses" / "WK-001.json").read_text())["name"]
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
    assert report_pdf.file_name(body, 1) == "TraceX-report-2026-12-07.pdf"
    body.pop("generated_at")
    assert report_pdf.file_name(body, 1) == "TraceX-report-undated.pdf"


def test_the_footer_names_the_project_and_carries_no_format_id() -> None:
    document = report_pdf.build_document(_body())
    assert document.footer_left == "TraceX scan report, Payments service"
    assert "report-2" not in document.footer_left


def test_the_footer_keeps_to_the_report_name_when_no_name_was_recorded() -> None:
    body = _body()
    body.pop("project")
    assert report_pdf.build_document(body).footer_left == "TraceX scan report"


def test_the_count_columns_are_right_aligned_and_fit_the_page() -> None:
    document = report_pdf.build_document(_body())
    coverage = next(s for s in document.sections if s.title == "Coverage")
    table = coverage.tables[0]
    assert table.columns[2:4] == ("Eligible", "Reviewed")
    assert table.align[2:4] == ("right", "right")
    assert table.align[0] == "left"
    assert sum(table.widths) <= report_pdf.CONTENT_WIDTH


def test_a_long_limitation_is_broken_for_display_without_changing_the_string() -> None:
    text = ("risk is a rule-based policy: severity comes from the reviewed record, plus signals from a pinned "
            "snapshot; no CVSS vector is produced, and exposure is a declaration the owner makes")
    body = _body(limitations=[text])
    section = next(s for s in report_pdf.build_document(body).sections if s.title == "Limitations")
    drawn = [line.text for line in section.lines]
    assert len(drawn) > 1
    # Drop the list number from the first line: what remains, joined by single spaces, is the stored string exactly.
    pieces = [drawn[0].split(". ", 1)[1], *drawn[1:]]
    assert " ".join(pieces) == text
    assert text in _pdf_text(report_pdf.render_body(json.dumps(body)))


def test_a_clause_break_inside_a_parenthesis_is_not_taken() -> None:
    text = ("exploit signals: CISA KEV (CC0 1.0) and FIRST EPSS (published free of charge, attribution requested; "
            "no formal licence text exists as of 2026-12-02) from pinned snapshots")
    section = next(s for s in report_pdf.build_document(_body(limitations=[text])).sections
                   if s.title == "Limitations")
    drawn = [line.text for line in section.lines]
    pieces = [drawn[0].split(". ", 1)[1], *drawn[1:]]
    # Still verbatim.
    assert " ".join(pieces) == text
    # The semicolon inside the parenthesis is not a break point, and no piece opens a bracket it does not close.
    assert all(not piece.endswith("requested;") for piece in pieces)
    assert all(piece.count("(") == piece.count(")") for piece in pieces)
    assert text in _pdf_text(report_pdf.render_body(json.dumps(_body(limitations=[text]))))


def test_a_long_body_breaks_into_pages_without_losing_a_limitation() -> None:
    body = _body(limitations=[f"limitation {n}: " + "detail " * 12 for n in range(1, 61)])
    pdf = report_pdf.render_body(json.dumps(body))
    drawn = _pdf_text(pdf)
    assert "Page 2 of" in drawn or "Page 3 of" in drawn
    for n in range(1, 61):
        assert f"limitation {n}:" in drawn
