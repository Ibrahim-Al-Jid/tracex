"""The report body is an open, versioned document for R1 (ADR-050), and its shape is recorded here.

ADR-050 deferred a typed OpenAPI component for the report body; its later decision of 2026-12-13 declares one, because
the plan chose to revise the contract rather than leave the report untyped for the work that builds on it (TX-029). The
deferral of the *shape* is untouched: the export document and the served body are still open documents, a fixture
records the shape they have today, and this test fails when a field is added, removed or retyped without the decision
that goes with it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import text
from tests.helpers import seed_report
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401
from tests.test_status_contract import _scan  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT = REPO_ROOT / "contracts" / "openapi" / "tracex.openapi.json"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "report-body-shape.json"

PAYLOAD: dict[str, Any] = {
    "schema_version": "report-1",
    "scan_id": "0f0e0d0c-0b0a-4908-8706-050403020100",
    "run_id": "1f0e0d0c-0b0a-4908-8706-050403020100",
    "status": "completed",
    "generated_at": "2026-12-09T00:00:00+00:00",
    "partial": False,
    "project": {"name": "p", "id": "2f0e0d0c-0b0a-4908-8706-050403020100"},
    "asset": {"kind": "source", "identifier": "repo"},
    "artifact_version_id": "3f0e0d0c-0b0a-4908-8706-050403020100",
    "snapshot_digest": "a" * 64,
    "findings": [
        {
            "finding_id": "4f0e0d0c-0b0a-4908-8706-050403020100",
            "weakness_id": "WK-001",
            "weakness_name": "Weak secret",
            "severity": "high",
            "priority": "P1",
            "confidence": "high",
            "validation_state": "validated",
            "locator": {"path": "a.py", "start_line": 1, "end_line": 2},
            "suggested_resolution": "Use the safe setting.",
            "evidence": [{"id": "5f0e0d0c-0b0a-4908-8706-050403020100", "source_kind": "code", "content_digest": "b" * 64}],
        }
    ],
    "coverage": {"counts": {"executed": 1, "skipped": 0}},
    "limitations": ["One limitation."],
}


def _shape(value: Any) -> Any:
    """The shape of a document: its keys, its list elements and the type of each leaf, with no values."""
    if isinstance(value, dict):
        return {key: _shape(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    if value is None:
        return "null"
    return type(value).__name__


def test_the_export_document_has_the_recorded_shape(env) -> None:  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, zip_bytes({"a.js": b"x=1"}), "key-shape-0001")
    with eng.begin() as c:
        run = c.execute(text("SELECT id FROM review_runs LIMIT 1")).scalar_one()
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": run})
        seed_report(c, pid, run, PAYLOAD)
    exported = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    assert exported.status_code == 200, exported.text
    shape = _shape(exported.json())
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert shape == recorded


def test_the_export_stays_open_and_the_report_names_its_component() -> None:
    """ADR-050's later decision (2026-12-13): the report operation names the component, the export stays an open file.

    The export is a download of whatever was stored, including a body published under an earlier schema, so it declares
    an open object rather than promising a shape. The report route names `TracexReport`, which describes the body the
    projection writes today; `tests/test_report_contract.py` holds that schema to the projection's own keys.
    """
    spec = json.loads(CONTRACT.read_text(encoding="utf-8"))
    exported = spec["paths"]["/v1/projects/{project_id}/scans/{scan_id}/export"]["get"]["responses"]["200"]
    body = exported["content"]["application/json"]["schema"]
    # An open object: no component, and no shape beyond "an object whose keys are not promised".
    assert "$ref" not in body, "the export answers a component, which ADR-050 defers"
    assert body.get("type", "object") == "object" and body.get("additionalProperties") is True, body
    served = spec["paths"]["/v1/projects/{project_id}/scans/{scan_id}/report"]["get"]["responses"]["200"]
    assert served["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/TracexReport"
