"""A degraded run says so in the stored report, not only in a field the document does not show.

The report body carries `fallbacks` for the screens, and the PDF renders the body's limitations. Without a limitation
per fallback, a reader of the paper is told nothing about the unit whose model was unreachable, and a review that was
partly static reads as an ordinary one. These tests pin the line the publish stage adds, that it carries nothing but the
unit and the public reason code, that a complete run adds none, and that the rendered PDF carries it.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from tracex.engine.stages.publish import fallback_limitations
from tracex.infrastructure.render import pdf as report_pdf
from tracex.modules.reviews import projection

NOW = datetime(2026, 12, 12, 21, 0, tzinfo=UTC)


def _fallback(unit: str, reason: str = "unavailable", message: str = "The model could not be reached.") -> dict[str, object]:
    return {"unit": unit, "reason": reason, "message": message, "degraded": True, "model_calls": 2, "charged_tokens": 40}


def _body(limitations: list[str], fallbacks: list[dict[str, object]]) -> dict[str, Any]:
    """The body the publish stage builds, with the limitation the stage computed.

    `build_body` answers the canonical JSON string; this parses it so a test can read a field or hand it to the renderer.
    """
    body: dict[str, Any] = json.loads(projection.build_body(projection.ReportInputs(
        run_id="run-1", scan_id="scan-1", project_id="proj-1", project_name="demo", asset_id="asset-1",
        asset_name="demo-src", artifact_version_id="av-1", scope_id="scope-1", partial=False, generated_at=NOW,
        snapshot_digest="d" * 64,
        occurrences=[{"finding_id": "f1", "fingerprint": "fp-a", "weakness_id": "WK-001",
                      "locator": {"path": "a.py", "start_line": 3}, "severity": "medium", "confidence": "high",
                      "priority": "P2", "validation_state": "validated", "lifecycle": "new", "needs_review": False,
                      "merged_observations": 1, "evidence": [], "evidence_digest": "a" * 64,
                      "occurrence_id": "occ-1", "suggested_resolution": None}],
        counts={"executed": 1}, coverage_records=[{"check_id": "CAP-1", "state": "executed", "reason": None,
                                                   "eligible_count": 1, "reviewed_count": 1}],
        inapplicable=[], exclusions=[], comparison={"previous_run_id": None, "new": 1, "persisting": 0, "reopened": 0,
                                                    "not_observed": [], "not_comparable": []},
        limitations=limitations, code_index={"files": 1}, manifest=None, fallbacks=fallbacks,
        model={"provider": "none", "models": [], "calls": 0, "charged_tokens": 0, "stopped": False},
    )))
    return body


def test_a_fallback_adds_one_limitation_naming_the_unit_and_the_public_reason() -> None:
    lines = fallback_limitations([_fallback("agent:b", reason="timeout"), _fallback("agent:a")])
    # In unit order, one line each, and the reason is the public code the report already exposes.
    # A space after the unit, not a colon: the renderer's token boundary excludes a colon, so "agent:a: ..." would be
    # filed as a standing limitation rather than as this run's own.
    assert lines == [
        "agent:a model judgment unavailable (unavailable); a static fallback was used and the deterministic results "
        "stand for this unit",
        "agent:b model judgment unavailable (timeout); a static fallback was used and the deterministic results "
        "stand for this unit",
    ]


def test_a_limitation_carries_no_message_and_nothing_a_provider_said() -> None:
    provider_text = "401 Unauthorized from https://openrouter.ai/api/v1 (key sk-or-v1-secret)"
    lines = fallback_limitations([_fallback("agent:a", message=provider_text)])
    assert provider_text not in lines[0]
    assert "sk-or-v1" not in lines[0] and "http" not in lines[0]
    # Only the unit and the reason: the message stays in the field the screens read.
    assert lines[0].count("(") == 1


def test_an_entry_without_a_unit_is_skipped_rather_than_raising() -> None:
    # This runs inside the publication transaction: a malformed entry must not cost the report.
    assert fallback_limitations([{"reason": "unavailable"}]) == []
    assert fallback_limitations([{"unit": "  ", "reason": "unavailable"}]) == []


def test_a_report_with_no_fallbacks_adds_no_limitation() -> None:
    assert fallback_limitations([]) == []


def test_the_limitation_is_persisted_in_the_stored_body() -> None:
    fallbacks = [_fallback("agent:a", reason="unavailable")]
    limitations = ["no model analysis: deterministic rules only"] + fallback_limitations(fallbacks)
    body = _body(limitations, fallbacks)
    # The stored body is the canonical serialisation, so the line survives into what a reader downloads.
    assert fallback_limitations(fallbacks)[0] in json.dumps(body)


def test_the_rendered_pdf_carries_the_limitation() -> None:
    fallbacks = [_fallback("agent:a", reason="unavailable")]
    line = fallback_limitations(fallbacks)[0]
    body = _body([line], fallbacks)
    drawn = _pdf_text(report_pdf.render_body(json.dumps(body)))
    # The PDF draws the limitations of the stored body, so the sentence is on the paper a reader gets.
    assert "model judgment unavailable (unavailable)" in drawn


def _pdf_text(pdf: bytes) -> str:
    """Every string the PDF draws, in order, joined with spaces.

    This renderer writes uncompressed content streams, so a real extraction is a pattern over the `Tj` operands rather
    than a substring guess on the file: a line that wrapped is still one string here.
    """
    import re

    pattern = re.compile(rb"\(((?:[^()\\]|\\.)*)\) Tj")
    pieces = []
    for match in pattern.finditer(pdf):
        raw = re.sub(rb"\\([()\\])", rb"\1", match.group(1))
        pieces.append(raw.decode("latin-1"))
    return " ".join(pieces)
