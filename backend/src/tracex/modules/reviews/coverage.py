"""Coverage computed from what the snapshot contains and what the tool actually read (Blueprint 04/05).

One record per registered capability, plus one `unsupported` record for every other server framework the snapshot
imports (ADR-017: Express only in R1), so a Fastify or Koa project is never reported as simply "not applicable".
Eligible files are the snapshot files a capability applies to. Reviewed
files are the eligible files the analyser reported as scanned, never an estimate. A capability with no eligible
file is `not_applicable` with a reason; one whose eligible files were not read is `skipped` with a reason (the database
CHECK has no `not_executed` state). A capability may declare `applicability.when_missing`: a documented skip, e.g. no lockfile.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from tracex.deterministic.plan import file_matches
from tracex.modules.ingestion.snapshot import SnapshotFile


@dataclass(frozen=True)
class CoverageRecord:
    check_id: str
    state: str  # executed | not_applicable | skipped
    reason: str | None
    eligible: int
    reviewed: int
    declared: bool = False  # a documented skip (nothing to run on), not a failure to read eligible files
    # Which config file shaped this check's verdict, as a repository-relative path, when its tool runs with one. A
    # check whose tool reads no config carries None: the column is evidence, so an empty value has to mean "no file",
    # never "not recorded".
    config_path: str | None = None


def eligible_files(cap: dict[str, Any], files: list[SnapshotFile]) -> list[SnapshotFile]:
    return [file for file in files if file_matches(cap, file)]


# Server frameworks TraceX recognises and does not analyse. A package specifier (or its scope prefix, ending in "/")
# maps to the name shown in the coverage reason. A framework a registered capability lists in "frameworks" is
# supported and never reported here.
KNOWN_FRAMEWORKS: dict[str, str] = {
    "fastify": "Fastify", "@fastify/": "Fastify", "koa": "Koa", "@koa/": "Koa", "@nestjs/": "NestJS", "@hapi/": "hapi", "hapi": "hapi",
    "flask": "Flask", "django": "Django",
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
NOT_SERVER_FRAMEWORKS = {"npm", "pypi"}


def framework_records(capabilities: dict[str, dict[str, Any]], modules: set[str]) -> list[CoverageRecord]:
    supported = {str(f).lower() for cap in capabilities.values() for f in cap.get("frameworks", [])} - NOT_SERVER_FRAMEWORKS
    display = {name.lower(): name for name in KNOWN_FRAMEWORKS.values()}
    scope = ", ".join(display.get(f, f.capitalize()) for f in sorted(supported)) or "none"
    return [
        CoverageRecord(f"framework:{name.lower().replace('.', '')}", "unsupported",
                       f"{name} is not supported; only {scope} is analysed in the current supported scope", 0, 0)
        for name in sorted(detected_frameworks(modules)) if name.lower() not in supported
    ]


def compute_coverage(capabilities: dict[str, dict[str, Any]], files: list[SnapshotFile], scanned: set[str],
                     plan: Any = None, modules: set[str] | None = None, *,
                     tool_scanned: dict[str, list[str]] | None = None,
                     tool_failures: dict[str, str] | None = None,
                     tool_configs: dict[str, str] | None = None) -> list[CoverageRecord]:
    """One record per capability, plus one `unsupported` record per other framework found in `modules` (ADR-017).
    With a scan plan (R1.2 C6), eligibility and the not_applicable reason come from the plan, so framework applicability,
    excluded dependency directories and minified bundles are honoured; without one, language alone decides, as in the
    foundation spike."""
    records = []
    reviewed_by_tool = {tool: set(paths) for tool, paths in (tool_scanned or {}).items()}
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
        # A capability with no tool behind it still gets a coverage record; it simply never matches a tool
        # failure or a per-tool read set.
        tool_id = cap.get("tool_id")
        if tool_failures and tool_id in tool_failures:
            records.append(CoverageRecord(cap["id"], "failed", tool_failures[tool_id], len(eligible), 0))
            continue
        tool_reads = reviewed_by_tool.get(tool_id, set()) if tool_id is not None else set()
        paths = scanned if tool_scanned is None else tool_reads
        reviewed = [f for f in eligible if f.path in paths]
        if not reviewed:
            records.append(CoverageRecord(cap["id"], "skipped", "the analyser read none of the eligible files", len(eligible), 0))
        else:
            # The gap is only knowable when the caller says what each tool read; a caller that passes one
            # scanned set for the whole run has no per-tool answer, so it gets no gap.
            gap = ("the analyser did not report reading every eligible file"
                   if tool_scanned is not None and len(reviewed) < len(eligible) else None)
            records.append(CoverageRecord(cap["id"], "executed", gap, len(eligible), len(reviewed)))
    if tool_configs:
        # The config is the tool's, not the check's: one tool run resolves one file for every check it covers, so the
        # record says which file that was rather than repeating it per check.
        records = [replace(rec, config_path=tool_configs[capabilities[rec.check_id]["tool_id"]])
                   if rec.check_id in capabilities and capabilities[rec.check_id].get("tool_id") in tool_configs
                   else rec for rec in records]
    records.extend(framework_records(capabilities, modules or set()))
    return records

#: The four states a coverage row may hold, and the only ones the table accepts.
ROW_STATES = ("executed", "failed", "skipped", "not_applicable")


def reason_code(reason: str | None) -> str:
    """A coverage row's reason code: the record's sentence, reduced to one token, capped where the column is.

    ``coverage_records`` keeps the sentence a person reads; a row keeps a code a query can group by. Deriving it from
    the sentence rather than inventing a second vocabulary keeps the two in step: there is nothing to forget to update.
    """
    if not reason:
        return "unrecorded_reason"
    code = re.sub(r"[^a-z0-9]+", "_", reason.lower()).strip("_")
    return (code or "unrecorded_reason")[:64]


def coverage_row_plan(capabilities: dict[str, dict[str, Any]], files: list[SnapshotFile],
                      records: list[CoverageRecord], tool_scanned: dict[str, list[str]] | None = None,
                      tools: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The coverage rows a run writes: one per capability per target, with the state and the reason it holds.

    A target is what the check was pointed at, not every file it opened: a tree scanner is pointed at the snapshot and
    writes one row for it, while a lockfile reader is pointed at each lockfile it read and writes one row for each. A
    capability that did not run writes a single row against the snapshot carrying the reason, so "not executed" can
    never read as "nothing found" (phase 5, step 0.3).
    """
    tools = tools or {}
    scanned_by_tool = {tool: set(paths) for tool, paths in (tool_scanned or {}).items()}
    paths_in_tree = {f.path for f in files}
    rows: list[dict[str, Any]] = []
    for record in records:
        cap = capabilities.get(record.check_id)
        if cap is None:  # a record for something that is not a capability, e.g. an agent's own coverage
            continue
        tool_id = cap.get("tool_id")
        tool = tools.get(tool_id or "", {})
        tool_version = cap.get("tool_version") or tool.get("version")
        # A framework the engine does not support is not a failure of the check: the row says not_applicable with the
        # reason, which is what the record already means. Anything else unrecognised is a failure, never a silent pass.
        # `coverage_records` holds six states; a row holds four. Two of the six are not a per-target outcome:
        # `unsupported` is a framework the engine does not support, which is not_applicable here, and `budget_limited`
        # is a run that ran out of budget before it finished, which is skipped with the reason rather than failed. A
        # capability that failed is failed, and anything unrecognised is failed too, never a silent pass.
        state = record.state if record.state in ROW_STATES else {
            "unsupported": "not_applicable", "budget_limited": "skipped"}.get(record.state, "failed")
        if state != "executed":
            rows.append({"capability_id": cap["id"], "target": ".", "state": state,
                         "reason_code": reason_code(record.reason), "tool_id": tool_id, "tool_version": tool_version})
            continue
        if tool.get("mode") == "source_tree":
            targets = ["."]
        else:
            read = scanned_by_tool.get(tool_id or "", set()) & paths_in_tree
            targets = sorted(read) or ["."]
        rows.extend({"capability_id": cap["id"], "target": target, "state": "executed", "reason_code": None,
                     "tool_id": tool_id, "tool_version": tool_version} for target in targets)
    return rows

