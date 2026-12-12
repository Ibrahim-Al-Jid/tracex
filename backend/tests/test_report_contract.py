"""The declared report body and the stored one are the same document, key for key.

The projection decides what a report says and writes it once, at publish; the contract describes that body so a client
generated from it does not fall back to ``Record<string, unknown>``. Nothing keeps the two together but this file: it
builds a body with the projection and compares the key sets, which is a stronger check than a count of fields (two
mistakes that cancel out still change the set).
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from tracex.api.schemas.report import TracexReport
from tracex.modules.reviews import projection


def _body() -> dict[str, Any]:
    """A published body with every optional part present: one finding, one fallback, a comparison, a manifest."""
    body = projection.build_payload(projection.ReportInputs(
        run_id="r-contract", scan_id="s-contract", project_id="p-contract", project_name="Alpha",
        asset_id="a-contract", asset_name="express-app.zip", artifact_version_id="av-contract",
        scope_id="sc-contract", partial=False, generated_at=datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
        snapshot_digest="a" * 64,
        occurrences=[{
            "finding_id": "f-1", "fingerprint": "fp-1", "weakness_id": "WK-001", "validation_state": "validated",
            "locator": {"path": "src/a.js", "start_line": 1, "end_line": 2}, "evidence_digest": "b" * 64,
            "merged_observations": 1, "severity": "high", "confidence": "high", "priority": "P1",
            "occurrence_id": "o-1", "needs_review": False, "lifecycle": "open",
            "evidence": [{"id": "e-1", "locator": {"path": "src/a.js"}, "content_digest": "c" * 64,
                          "source_kind": "static"}],
            "suggested_resolution": None,
            "snippet": {"path": "src/a.js", "start_line": 1, "end_line": 2, "digest": "d" * 64, "masked_lines": 0,
                        "verification": "digest_verified",
                        "lines": [{"number": 1, "text": "x", "offending": True}]},
            "snippet_status": "stored",
        }],
        counts={"executed": 1},
        coverage_records=[{"check_id": "CAP-WK-014-session-cookie-httponly", "state": "executed", "reason": None,
                           "eligible_count": 1, "reviewed_count": 1}],
        inapplicable=[{"check_id": "CAP-WK-900", "reason": "not_applicable_language"}],
        exclusions=[{"path": "vendor/nested.zip", "reason": "nested_archive_not_opened"}],
        comparison={"previous_run_id": "r-previous", "new": 1, "persisting": 0, "reopened": 0,
                    "not_observed": [{"finding_id": "f-old", "fingerprint": "fp-old", "weakness_id": "WK-001",
                                      "path": "src/a.js"}],
                    "not_comparable": [{"finding_id": "f-old2", "fingerprint": "fp-old2", "weakness_id": "WK-002",
                                        "path": "src/b.js", "reason": "not_in_snapshot"}]},
        limitations=["code blocks: 1 finding(s) show no block (digest_mismatch)"], code_index={"files": 3},
        manifest={"id": "m-1", "schema_version": "manifest-1", "classifier_version": "classifier-1",
                  "versions": {"semgrep": "1.99.0"}, "budgets": {"model_calls_per_review": 12},
                  "config_digest": "e" * 64},
        fallbacks=[{"unit": "agent:specialist-1", "reason": "model_unreachable",
                    "message": "The model was unreachable, so the static answer stood in for it.",
                    "degraded": True, "model_calls": 2, "charged_tokens": 1450}],
        model={"provider": "openrouter", "models": ["m"], "calls": 3, "charged_tokens": 900, "stopped": False},
    ))
    assert isinstance(body, dict)
    return body


def _schema() -> dict[str, Any]:
    return TracexReport.model_json_schema()


def test_the_declared_fields_are_exactly_the_keys_the_projection_writes():
    assert set(_schema()["properties"]) == set(_body())


def test_nothing_is_declared_required_that_a_published_body_does_not_carry():
    assert set(_schema().get("required", [])) <= set(_body())


def test_the_parts_a_report_reader_needs_are_typed_and_not_left_open():
    properties = _schema()["properties"]
    for name in ("project", "asset", "manifest", "fallbacks", "comparison", "coverage", "findings"):
        assert properties[name] not in ({}, {"type": "object"}), f"{name} is declared as an untyped object"
    # The two open objects are open on purpose: a locator's keys follow the analyzer, and the code index is a summary.
    assert "additionalProperties" in properties["code_index"]
    finding = _schema()["$defs"]["ReportFindingOut"]["properties"]
    assert "additionalProperties" in finding["locator"]
    assert "snippet" in finding and "snippet_status" in finding
