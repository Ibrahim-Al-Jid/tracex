"""The report reads its findings in the order its own caption promises (ERR-21).

The stored body orders findings by weakness id, which is a stable identity and not an order a reader wants: a low
finding in WK-001 was printed above a critical one in WK-002, under a caption saying the table was in priority order, and
the verdict's "first in ..." pointed at the low one's location. One order now decides the table, the detail sections and
the verdict.
"""

from __future__ import annotations

import json
from typing import Any

from tracex.infrastructure.render import pdf as report_pdf


def _finding(weakness_id: str, severity: str, priority: str, path: str, line: int) -> dict[str, Any]:
    return {
        "finding_id": f"{weakness_id.lower()}-0000-0000-0000-000000000000", "fingerprint": "f" * 64,
        "weakness_id": weakness_id, "validation_state": "validated",
        "locator": {"path": path, "start_line": line, "end_line": line}, "evidence_digest": "a" * 64,
        "merged_observations": 1, "severity": severity, "confidence": "high", "priority": priority,
        "exposure": "unknown", "asset_criticality": "unknown", "occurrence_id": "occ-1", "needs_review": False,
        "origin": "rule", "agent_notes": [], "lifecycle": "new",
        "validation": {"evidence_level": "E3", "method": "predicates", "policy_version": "p",
                       "predicates": [], "contradictions": []},
        "evidence": [], "suggested_resolution": "",
    }


def _body(findings: list[dict[str, Any]]) -> str:
    body = {
        "schema_version": "report-3", "scan_id": "s", "run_id": "r", "status": "completed",
        "generated_at": "2026-01-01T00:00:00Z", "snapshot_digest": "a" * 64, "partial": False,
        "project": {"name": "Acme"}, "asset": {"identifier": "acme/app"}, "scopes": [], "exclusions": [],
        "comparison": {}, "code_index": {}, "coverage": {"counts": {"executed": 3}, "records": []},
        "not_applicable": [], "findings": findings, "limitations": [],
    }
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sections(body: str):  # type: ignore[no-untyped-def]
    document = report_pdf.build_document(json.loads(body))
    return {section.title: section for section in document.sections}, document


def test_the_table_is_in_the_order_its_caption_names() -> None:
    low = _finding("WK-001", "low", "P3", "src/a.js", 4)
    critical = _finding("WK-002", "critical", "P0", "src/b.js", 9)
    sections, _ = _sections(_body([low, critical]))  # body order: the low one first
    findings = sections["Findings"]
    assert findings.lines[0].text == "One row per finding, ordered by severity, then priority, then location."
    assert [row[1] for row in findings.tables[0].rows] == ["WK-002", "WK-001"]


def test_the_verdict_points_at_the_worst_finding_not_at_the_first_row_of_the_body() -> None:
    low = _finding("WK-001", "low", "P3", "src/a.js", 4)
    critical = _finding("WK-002", "critical", "P0", "src/b.js", 9)
    sections, _ = _sections(_body([low, critical]))
    verdict = sections["Verdict"].lines[0].text
    assert "worst severity critical" in verdict
    assert "first in src/b.js:9" in verdict


def test_two_findings_of_one_severity_are_ordered_by_priority_then_place() -> None:
    late = _finding("WK-004", "medium", "P2", "src/z.js", 2)
    early_p1 = _finding("WK-003", "medium", "P1", "src/z.js", 40)
    early_p2 = _finding("WK-005", "medium", "P2", "src/a.js", 1)
    sections, _ = _sections(_body([late, early_p1, early_p2]))
    assert [row[1] for row in sections["Findings"].tables[0].rows] == ["WK-003", "WK-005", "WK-004"]


def test_the_detail_sections_read_in_the_same_order_as_the_table() -> None:
    """A page that lists one finding first and details another first is two answers to one question."""
    low = _finding("WK-001", "low", "P3", "src/a.js", 4)
    critical = _finding("WK-002", "critical", "P0", "src/b.js", 9)
    sections, _ = _sections(_body([low, critical]))
    detail = sections["Finding detail"].lines
    assert detail[0].text.startswith("wk-002-0")  # the reference is the finding id's first eight characters
    assert detail[0].text != detail[-1].text
