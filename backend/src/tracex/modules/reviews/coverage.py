"""Coverage computed from what the snapshot contains and what the tool actually read (Blueprint 04/05).

One record per registered capability. Eligible files are the snapshot files a capability applies to. Reviewed
files are the eligible files the analyser reported as scanned, never an estimate. A capability with no eligible
file is `not_applicable` with a reason; one whose eligible files were not read is `skipped` with a reason (the database
CHECK has no `not_executed` state). A capability may declare `applicability.when_missing`: a documented skip, e.g. no lockfile.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracex.modules.ingestion.snapshot import SnapshotFile


@dataclass(frozen=True)
class CoverageRecord:
    check_id: str
    state: str  # executed | not_applicable | skipped
    reason: str | None
    eligible: int
    reviewed: int
    declared: bool = False  # a documented skip (nothing to run on), not a failure to read eligible files


def eligible_files(cap: dict[str, Any], files: list[SnapshotFile]) -> list[SnapshotFile]:
    # By file name when the capability names files (lockfiles, package.json), otherwise by language. Framework
    # applicability belongs to the capability registry work (R1.2 C6) and plugs in here.
    names = cap.get("applicability", {}).get("requires_any_file_named")
    if names:
        return [f for f in files if f.path.rsplit("/", 1)[-1] in names and "node_modules" not in f.path.split("/")]
    return [f for f in files if f.language in cap["languages"]]


def compute_coverage(capabilities: dict[str, dict[str, Any]], files: list[SnapshotFile], scanned: set[str]) -> list[CoverageRecord]:
    records = []
    for cap_id in sorted(capabilities):
        cap = capabilities[cap_id]
        eligible = eligible_files(cap, files)
        reviewed = [f for f in eligible if f.path in scanned]
        missing = cap.get("applicability", {}).get("when_missing", {})
        if not eligible and missing.get("state") == "skipped":
            records.append(CoverageRecord(cap["id"], "skipped", missing["reason"], 0, 0, declared=True))
        elif not eligible:
            reason = cap.get("applicability", {}).get("not_applicable_reason", "no files in a supported language")
            records.append(CoverageRecord(cap["id"], "not_applicable", reason, 0, 0))
        elif not reviewed:
            records.append(CoverageRecord(cap["id"], "skipped", "the analyser read none of the eligible files", len(eligible), 0))
        else:
            records.append(CoverageRecord(cap["id"], "executed", None, len(eligible), len(reviewed)))
    return records
