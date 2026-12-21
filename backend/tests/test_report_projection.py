"""The stored report body is a pure projection, and its bytes are what ``projection_digest`` names.

These tests pin the two things that make the projection safe to move: the body is the canonical
serialisation of the payload (so a reader's digest check cannot drift), and the ordering inside it is a
property of the builder rather than of the order the pipeline happened to collect things in.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from tracex.modules.reviews import projection

NOW = datetime(2026, 12, 8, 21, 0, tzinfo=UTC)


def _inputs(**over: object) -> projection.ReportInputs:
    base: dict[str, object] = {
        "run_id": "run-1",
        "scan_id": "scan-1",
        "project_id": "proj-1",
        "project_name": "demo",
        "asset_id": "asset-1",
        "asset_name": "demo-src",
        "artifact_version_id": "av-1",
        "scope_id": "scope-1",
        "partial": False,
        "generated_at": NOW,
        "snapshot_digest": "d" * 64,
        "occurrences": [
            {"finding_id": "f2", "fingerprint": "fp-b", "weakness_id": "WK-002",
             "locator": {"path": "b.py", "start_line": 9}},
            {"finding_id": "f1", "fingerprint": "fp-a", "weakness_id": "WK-001",
             "locator": {"path": "a.py", "start_line": 3}},
        ],
        "counts": {"executed": 1, "failed": 0},
        "coverage_records": [{"check_id": "CAP-2", "state": "executed"},
                             {"check_id": "CAP-1", "state": "executed"}],
        "inapplicable": [],
        "exclusions": ["node_modules/"],
        "comparison": {"previous_run_id": None, "new": 2},
        "limitations": ["no model analysis: deterministic rules only"],
        "code_index": {"files": 2},
        "manifest": None,
        "fallbacks": [],
        "model": {"enabled": False},
    }
    base.update(over)
    return projection.ReportInputs(**base)  # type: ignore[arg-type]


def test_the_body_is_the_canonical_serialisation_of_the_payload() -> None:
    """A reader re-hashes what it was served, so the stored bytes and the digest must come from one rule."""
    inputs = _inputs()
    body = projection.build_body(inputs)
    assert body == json.dumps(projection.build_payload(inputs), sort_keys=True, separators=(",", ":"))
    assert projection.body_digest(body) == hashlib.sha256(body.encode()).hexdigest()


def test_the_schema_version_is_report_4() -> None:
    """ADR-050: a different body needs a versioned decision, not an edit here. report-4 is that decision (E1.4): the
    body carries the declared and observed sections, and a body published before them keeps saying report-3."""
    assert projection.REPORT_SCHEMA == "report-4"
    assert projection.build_payload(_inputs())["schema_version"] == "report-4"


def test_findings_and_coverage_are_ordered_by_the_builder_not_by_the_caller() -> None:
    """The order things were collected in must not reach the body: the digest has to be reproducible."""
    first = _inputs()
    second = _inputs(occurrences=list(reversed(first.occurrences)),
                     coverage_records=list(reversed(first.coverage_records)))
    assert projection.build_body(first) == projection.build_body(second)
    payload = projection.build_payload(first)
    assert [f["weakness_id"] for f in payload["findings"]] == ["WK-001", "WK-002"]
    assert [c["check_id"] for c in payload["coverage"]["records"]] == ["CAP-1", "CAP-2"]
    assert list(payload["coverage"]["counts"]) == ["executed", "failed"]


def test_a_partial_run_says_partial_and_a_complete_one_does_not() -> None:
    """Partial is a state a customer reads, not a detail of how the run ended."""
    assert projection.build_payload(_inputs(partial=True))["status"] == "partial"
    assert projection.build_payload(_inputs())["status"] == "completed"


def test_the_projection_carries_the_names_and_the_version_the_scan_used() -> None:
    """A later rename or a newer upload must not change what an old report says it reviewed."""
    payload = projection.build_payload(_inputs())
    assert payload["project"] == {"id": "proj-1", "name": "demo"}
    assert payload["asset"] == {"id": "asset-1", "identifier": "demo-src"}
    assert payload["artifact_version_id"] == "av-1"
    assert payload["scopes"] == [{"scope_id": "scope-1", "asset_id": "asset-1", "perspective": "source"}]
    assert payload["generated_at"] == NOW.isoformat()
