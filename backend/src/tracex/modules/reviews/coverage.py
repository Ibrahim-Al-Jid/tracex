"""Coverage computed from what the snapshot contains and what the tool actually read (Blueprint 04/05).

One record per registered capability, plus one `unsupported` record for every other server framework the snapshot
imports (ADR-017: Express only in R1), so a Fastify or Koa project is never reported as simply "not applicable".
Eligible files are the snapshot files a capability applies to. Reviewed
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


# Server frameworks TraceX recognises and does not analyse. A package specifier (or its scope prefix, ending in "/")
# maps to the name shown in the coverage reason. A framework a registered capability lists in "frameworks" is
# supported and never reported here.
KNOWN_FRAMEWORKS: dict[str, str] = {
    "fastify": "Fastify", "@fastify/": "Fastify", "koa": "Koa", "@koa/": "Koa", "@nestjs/": "NestJS", "@hapi/": "hapi", "hapi": "hapi",
    "restify": "Restify", "sails": "Sails", "hono": "Hono", "next": "Next.js", "@adonisjs/": "AdonisJS",
    "@feathersjs/": "Feathers", "@loopback/": "LoopBack", "polka": "Polka",
}


def detected_frameworks(modules: set[str]) -> set[str]:
    """Display names of the known frameworks among the external module specifiers a snapshot imports."""
    found: set[str] = set()
    for spec in modules:
        root = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
        for key, name in KNOWN_FRAMEWORKS.items():
            if spec == key or root == key or (key.endswith("/") and spec.startswith(key)):
                found.add(name)
    return found


# Tags in a capability's "frameworks" list that name an ecosystem or file type, not a server framework.
NOT_SERVER_FRAMEWORKS = {"npm"}


def framework_records(capabilities: dict[str, dict[str, Any]], modules: set[str]) -> list[CoverageRecord]:
    supported = {str(f).lower() for cap in capabilities.values() for f in cap.get("frameworks", [])} - NOT_SERVER_FRAMEWORKS
    scope = ", ".join(sorted(f.capitalize() for f in supported)) or "none"
    return [
        CoverageRecord(f"framework:{name.lower().replace('.', '')}", "unsupported",
                       f"{name} is not supported; only {scope} is analysed in the current supported scope", 0, 0)
        for name in sorted(detected_frameworks(modules)) if name.lower() not in supported
    ]


def compute_coverage(capabilities: dict[str, dict[str, Any]], files: list[SnapshotFile], scanned: set[str],
                     plan: Any = None, modules: set[str] | None = None) -> list[CoverageRecord]:
    """One record per capability, plus one `unsupported` record per other framework found in `modules` (ADR-017).
    With a scan plan (R1.2 C6), eligibility and the not_applicable reason come from the plan, so framework applicability,
    excluded dependency directories and minified bundles are honoured; without one, language alone decides, as in the
    foundation spike."""
    records = []
    for cap_id in sorted(capabilities):
        cap = capabilities[cap_id]
        app = cap.get("applicability", {})
        planned = plan.capabilities.get(cap_id) if plan is not None else None
        if planned is not None:
            eligible_paths = set(planned.eligible)  # built once, not once per file
            eligible = [f for f in files if f.path in eligible_paths]
            if planned.state == "skipped":  # a documented skip: nothing to run on, e.g. no lockfile
                records.append(CoverageRecord(cap["id"], "skipped", planned.reason, 0, 0, declared=True))
                continue
            if planned.state == "not_applicable":
                records.append(CoverageRecord(cap["id"], "not_applicable", planned.reason, 0, 0))
                continue
        else:
            eligible = eligible_files(cap, files)
            if not eligible:
                missing = app.get("when_missing", {})
                if missing.get("state") == "skipped":
                    records.append(CoverageRecord(cap["id"], "skipped", missing["reason"], 0, 0, declared=True))
                else:
                    records.append(CoverageRecord(
                        cap["id"], "not_applicable",
                        app.get("not_applicable_reason", "no files in a supported language"), 0, 0))
                continue
        reviewed = [f for f in eligible if f.path in scanned]
        if not reviewed:
            records.append(CoverageRecord(cap["id"], "skipped", "the analyser read none of the eligible files", len(eligible), 0))
        else:
            records.append(CoverageRecord(cap["id"], "executed", None, len(eligible), len(reviewed)))
    records.extend(framework_records(capabilities, modules or set()))
    return records
