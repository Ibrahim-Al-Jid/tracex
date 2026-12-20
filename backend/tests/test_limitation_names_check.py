"""A limitation names a check as a whole token, and both places that ask use one rule (IMP-47).

The publish stage asked whether a coverage record's id appears in a limitation with `rec["check_id"] in line`, and the
renderer's reason guarantee asked with `check_id not in "\\n".join(limitations)`. Both are substring tests, so an id that
is a prefix of another suppresses a line: a failed check could read as already explained because a different check
sharing its first characters had a sentence.
"""

from __future__ import annotations

import json

import pytest

from tracex.infrastructure.render import pdf as report_pdf


def _body(records: list[dict[str, str]], limitations: list[str]) -> str:
    body = {
        "schema_version": "report-3", "scan_id": "s", "run_id": "r", "status": "partial",
        "generated_at": "2026-01-01T00:00:00Z", "snapshot_digest": "a" * 64, "partial": True,
        "project": {"name": "Acme"}, "asset": {"identifier": "acme/app"}, "scopes": [], "exclusions": [],
        "comparison": {}, "code_index": {}, "coverage": {"counts": {"failed": 1}, "records": records},
        "not_applicable": [], "findings": [], "limitations": limitations,
    }
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_a_check_sharing_a_prefix_does_not_excuse_the_one_that_did_not_run() -> None:
    body = _body([{"check_id": "CAP-WK-001", "state": "failed"}],
                 ["check CAP-WK-0010-express-session did not run"])
    with pytest.raises(ValueError, match="CAP-WK-001"):
        report_pdf.build_document(json.loads(body))


def test_a_line_that_names_the_check_does_excuse_it() -> None:
    body = _body([{"check_id": "CAP-WK-001", "state": "failed"}],
                 ["check CAP-WK-001 was not reviewed: semgrep exited 1"])
    assert report_pdf.build_document(json.loads(body)).sections


def test_the_publish_stage_asks_the_same_question() -> None:
    from tracex.engine.stages.publish import _unnamed_coverage

    records = [{"check_id": "CAP-WK-001", "state": "failed", "reason": "exited 1"}]
    assert len(_unnamed_coverage(records, ["check CAP-WK-0010-express-session did not run"])) == 1
    assert _unnamed_coverage(records, ["check CAP-WK-001 was not reviewed: exited 1"]) == []
