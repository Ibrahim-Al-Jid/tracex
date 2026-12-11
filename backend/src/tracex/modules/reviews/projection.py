"""The report body: one pure projection from what a run decided to the document that is stored.

Publication writes a report row whose ``projection_digest`` is the SHA-256 of the body this module builds.
That makes the body's bytes part of the contract: a change in a key, a value or the serialisation changes
every digest and breaks the served-report integrity check. So the projection is a pure function of values
that are already decided - no database handle, no clock, no filesystem - and it is tested on its own
(:mod:`tests.test_report_projection`) as well as through the pipeline.

``schema_version`` stays ``report-3`` (ADR-050). Nothing here decides what a report says; the pipeline
decides that and hands the decisions in.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

# The report schema this builder writes. Fixed at report-3: the body is a versioned document for R1 and a
# new shape needs a versioned decision and historical compatibility (ADR-050), not a silent change here.
REPORT_SCHEMA = "report-3"


def schema_number(schema: str | None = None) -> int:
    """The number the stored row carries for a schema string, so the two cannot drift.

    The body names its schema as ``report-3`` and the ``reports`` row stores 3; the row's value is derived here rather
    than written a second time in the publish step, because a row that disagrees with its own body is exactly what a
    reader would use to decide the body is not the one that was published.
    """
    schema = REPORT_SCHEMA if schema is None else schema
    try:
        return int(schema.rsplit("-", 1)[1])
    except (IndexError, ValueError) as exc:
        raise ValueError(f"report schema {schema!r} carries no version number") from exc


@dataclass(frozen=True)
class ReportInputs:
    """Everything the stored body is built from, as values, so the projection cannot read anything else.

    Each field is already final when it arrives: the findings the run published, the coverage records it
    wrote, the limitations it derived, the manifest it recorded. Passing them here keeps the builder free
    of the transaction, the snapshot directory and the model gateway, which is what makes it testable.
    """

    run_id: str
    scan_id: str
    project_id: str
    project_name: str | None
    asset_id: str
    asset_name: str | None
    artifact_version_id: str
    scope_id: str
    partial: bool
    generated_at: datetime
    snapshot_digest: str
    occurrences: list[dict[str, Any]]
    counts: dict[str, int]
    coverage_records: list[dict[str, Any]]
    inapplicable: list[dict[str, Any]]
    exclusions: list[str]
    comparison: dict[str, Any]
    limitations: list[str]
    code_index: dict[str, Any]
    manifest: dict[str, Any] | None
    fallbacks: list[dict[str, Any]]
    model: dict[str, Any]


def build_payload(inputs: ReportInputs) -> dict[str, Any]:
    """The report document as stored. Names are recorded here, so a later rename cannot rewrite a report."""
    return {
        "schema_version": REPORT_SCHEMA,
        "run_id": inputs.run_id,
        "scan_id": inputs.scan_id,
        # Recorded now, so a report renders the names it was scanned under even after a rename.
        "project": {"id": inputs.project_id, "name": inputs.project_name},
        "asset": {"id": inputs.asset_id, "identifier": inputs.asset_name},
        "status": "partial" if inputs.partial else "completed", "generated_at": inputs.generated_at.isoformat(),
        "snapshot_digest": inputs.snapshot_digest,
        # The artifact version this run read, so a scan can be tied to the exact source version it reviewed.
        # The normalized digest alone does not do it: inventory rows are keyed by artifact version, and two
        # uploads can normalize to the same digest. It is written here, from the version this attempt opened,
        # rather than derived from the asset later, where a newer upload would silently repoint it.
        "artifact_version_id": inputs.artifact_version_id,
        "scopes": [{"scope_id": inputs.scope_id, "asset_id": inputs.asset_id, "perspective": "source"}],
        "findings": sorted(inputs.occurrences, key=lambda o: (o["weakness_id"], o["locator"]["path"],
                                                              o["locator"].get("start_line", 0), o["fingerprint"])),
        "coverage": {"counts": dict(sorted(inputs.counts.items())),
                     "records": sorted(inputs.coverage_records, key=lambda x: x["check_id"])},
        "not_applicable": inputs.inapplicable,
        "exclusions": inputs.exclusions,
        "comparison": inputs.comparison,
        "limitations": inputs.limitations, "partial": inputs.partial, "code_index": inputs.code_index,
        "manifest": inputs.manifest,
        # The static answers that stood in for model judgment (D4's fallback, surfaced at review level):
        # marked degraded, with the fixed safe message and the model accounting of the failed request.
        "fallbacks": sorted(inputs.fallbacks, key=lambda f: f["unit"]),
        "model": inputs.model,
    }


def build_body(inputs: ReportInputs) -> str:
    """The canonical serialisation stored in ``reports.payload_ref`` and hashed for ``projection_digest``."""
    return json.dumps(build_payload(inputs), sort_keys=True, separators=(",", ":"))


def body_digest(body: str) -> str:
    """The digest a report row carries and every reader re-checks against the body it was served."""
    return hashlib.sha256(body.encode()).hexdigest()
