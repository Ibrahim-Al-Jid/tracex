"""Coverage computed from what the snapshot contains and what the tool actually read (Blueprint 04/05).

One record per registered capability, plus one `unsupported` record for every other server framework the snapshot
imports (ADR-017: Express only in R1), so a Fastify or Koa project is never reported as simply "not applicable".
Eligible files are the snapshot files a capability applies to. Reviewed files are the eligible files the analyser
reported reading, never an estimate, and a tool that reports no read set is recorded as exactly that rather than
counted. A capability with no eligible file is `not_applicable` with a reason; one whose eligible files were not read is
`skipped` with a reason. Every state this module writes is in COVERAGE_STATES, which is the set the database CHECK
allows; `not_executed` is not one of them, and a state outside that tuple is a bug rather than a value the table would
refuse at write time (ERR-20). A capability may declare `applicability.when_missing`: a documented skip, e.g. no
lockfile.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.plan import file_matches


class CoverageState(StrEnum):
    """The eight states a coverage row may carry, which are the eight the table's CHECK allows.

    This is the run's answer about a check. It is not the status a tool run carries (``ToolStatus``), and one is never
    substituted for the other: :func:`coverage_state_for` is the one documented mapping from a tool outcome to the state
    a failed check is recorded in (ERR-20, IMP-19). ``unverified`` is the one state no check ever carries: it is the row
    for a stored artifact link the run could not confirm (ADR-057).
    """

    EXECUTED = "executed"
    SKIPPED = "skipped"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not_applicable"
    FAILED = "failed"
    BUDGET_LIMITED = "budget_limited"
    UNCLAIMED = "unclaimed"
    UNVERIFIED = "unverified"


#: The prefix a link's coverage row carries in ``check_id``. A link is not a check, so the row says so in the one column
#: every reader keys on: the run's check counts and the limitations leave it out (:func:`is_link_row`), and the row stays
#: in the report's coverage records where the reason it could not be confirmed is read.
LINK_CHECK_PREFIX = "artifact-link:"


def link_check_id(left_artifact_version_id: Any, right_artifact_version_id: Any) -> str:
    """The ``check_id`` of a link's coverage row: the prefix and the ordered pair the link names."""
    return f"{LINK_CHECK_PREFIX}{left_artifact_version_id}:{right_artifact_version_id}"


def is_link_row(check_id: str) -> bool:
    """Whether a coverage row is a link's rather than a check's. Every counter asks this before it counts."""
    return str(check_id).startswith(LINK_CHECK_PREFIX)


def link_coverage_record(left_artifact_version_id: Any, right_artifact_version_id: Any, *, reason: str) -> CoverageRecord:
    """The record a run writes for a stored link it could not confirm: ``unverified``, with the reason it gives.

    The row exists because the owner's declaration exists (ADR-057). It is not a failure of the run and not a check it
    skipped, so the reason is the link's own, and neither count is moved: no file was eligible and none was read.
    """
    return CoverageRecord(check_id=link_check_id(left_artifact_version_id, right_artifact_version_id),
                          state=CoverageState.UNVERIFIED, reason=reason, eligible=0, reviewed=0)


@dataclass(frozen=True)
class UnverifiedLink:
    """A stored link the run looked at and could not confirm: the ordered pair, and the reason it gives.

    ``artifact_links`` holds the owner's declaration (ADR-057); a run does not re-decide it, it says what it could not
    confirm about it. The pair is handed over rather than a built record so the row's shape, its state and its check id
    stay in this module, and a caller supplies only what it read.
    """

    left_artifact_version_id: Any
    right_artifact_version_id: Any
    reason: str


def link_records(links: Sequence[UnverifiedLink]) -> list[CoverageRecord]:
    """One record per ordered pair, carrying the last verdict taken (ADR-057).

    A pair is one statement, so a caller that hands the same pair twice - the declaration, and then a re-verification
    that still could not confirm it - gets one record, and it carries the later reason. The identity that makes it one
    row is the one the table's unique key holds under the run and the scope: the check id is the pair
    (:func:`link_check_id`) and the target is the snapshot, so a second verdict lands on the row the first one wrote
    instead of beside it.
    """
    by_check: dict[str, CoverageRecord] = {}
    for link in links:
        record = link_coverage_record(link.left_artifact_version_id, link.right_artifact_version_id, reason=link.reason)
        by_check[record.check_id] = record  # the later verdict wins and keeps the first one's place
    return [by_check[check_id] for check_id in sorted(by_check)]


#: A tool outcome and the coverage state it puts the check in. Every status a tool run can carry is here, including the
#: ones that are not the tool's fault: a timeout, a sandbox that would not start and a runner that refused the request
#: all leave the check not executed, which the table records as ``failed`` with the tool's own reason beside it.
TOOL_STATUS_TO_COVERAGE: dict[str, CoverageState] = {
    "ok": CoverageState.EXECUTED,
    "no_targets": CoverageState.SKIPPED,
    "failed": CoverageState.FAILED,
    "timeout": CoverageState.FAILED,
    "killed": CoverageState.FAILED,
    "sandbox_failed": CoverageState.FAILED,
    "rejected": CoverageState.FAILED,
    "missing_output": CoverageState.FAILED,
    "output_too_large": CoverageState.FAILED,
}


def coverage_state_for(tool_status: str) -> CoverageState:
    """The coverage state a tool outcome ends in. An unrecognised status is a failed check, never a clean one."""
    return TOOL_STATUS_TO_COVERAGE.get(str(tool_status), CoverageState.FAILED)


#: Every state a coverage row may carry, which is every state the table's CHECK allows (migration 0001, with
#: ``unclaimed`` added by 0032). Two writers produce them: this module computes ``executed``, ``skipped``,
#: ``unsupported``, ``not_applicable`` and ``failed``, and the publish stage writes ``unclaimed`` (a check no capability
#: owns) and ``budget_limited`` on an agent's own coverage row. The record and the row carry the same vocabulary; there
#: is no state here that the database would refuse, and none the database allows that a writer here does not produce
#: (ERR-20).
COVERAGE_STATES = tuple(state.value for state in CoverageState)


@dataclass(frozen=True)
class CoverageRecord:
    check_id: str
    state: str  # one of COVERAGE_STATES: executed | skipped | unsupported | not_applicable | failed | budget_limited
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
                     tool_scanned: dict[str, list[str] | None] | None = None,
                     tool_failures: dict[str, str] | None = None,
                     tool_configs: dict[str, str] | None = None,
                     unverified_links: Sequence[UnverifiedLink] = ()) -> list[CoverageRecord]:
    """One record per capability, plus one `unsupported` record per other framework found in `modules` (ADR-017),
    plus one `unverified` record per stored link the run could not confirm (ADR-057).
    With a scan plan (R1.2 C6), eligibility and the not_applicable reason come from the plan, so framework applicability,
    excluded dependency directories and minified bundles are honoured; without one, language alone decides, as in the
    foundation spike.

    ``tool_configs`` is keyed by check id, not by tool: a check that reads a config file ships its own copy and the run
    invokes the tool once per distinct copy, so the file named for a check is the one that check ran under.

    ``unverified_links`` is what the run read out of ``artifact_links`` and could not confirm. It belongs here rather
    than at the writer because a record is what every reader of this run sees: the rows the publish stage writes, the
    report body built from the same records, and the status view folded back from those rows. A row written without its
    record would be a coverage answer one reader has and another does not.
    """
    records = []
    # A ``None`` value is a tool that does not report which files it read, and it is carried as that rather than
    # flattened into an empty set: an empty set would say the tool read nothing (ERR-01).
    reviewed_by_tool = {tool: (None if paths is None else set(paths)) for tool, paths in (tool_scanned or {}).items()}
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
        tool_reads = (None if read_set_is_unknown(tool_id, tool_scanned)
                      else reviewed_by_tool.get(tool_id, set()) if tool_id is not None else set())
        if tool_reads is None:
            # The tool ran and its output does not say which files it read. The check executed, and the record says
            # what nobody can count instead of counting the tree the tool was handed (ERR-01).
            records.append(CoverageRecord(
                cap["id"], "executed",
                f"{tool_id} does not report which files it read, so this record counts no files", len(eligible), 0))
            continue
        # `scanned` is the fallback for a caller that passes no map at all, and no production caller does: the stage
        # supplies no per-tool answer and publish supplies the run's map. Only a capability with no tool behind it
        # takes it, because every tool-backed check with no map has already returned above as unreported.
        paths = scanned if tool_scanned is None else tool_reads
        reviewed = [f for f in eligible if f.path in paths]
        if not reviewed:
            records.append(CoverageRecord(cap["id"], "skipped", "the analyser read none of the eligible files", len(eligible), 0))
        else:
            # The gap is only knowable when the caller says what each tool read; a capability with no tool behind
            # it has no per-tool answer, so it gets no gap.
            gap = ("the analyser did not report reading every eligible file"
                   if tool_scanned is not None and len(reviewed) < len(eligible) else None)
            records.append(CoverageRecord(cap["id"], "executed", gap, len(eligible), len(reviewed)))
    if tool_configs:
        # The config is the check's own: every check that reads a config file ships its copy in its rules folder, and the
        # invocation that covered it ran the tool under that copy, so the record names the file this check ran under
        # rather than one file standing for a whole tool's run.
        records = [replace(rec, config_path=tool_configs[rec.check_id])
                   if rec.check_id in tool_configs else rec for rec in records]
    records.extend(framework_records(capabilities, modules or set()))
    # A stored link the run could not confirm is a record in the scope it read (ADR-057): the declaration exists, so the
    # run says it looked and could not confirm it. It is one record per pair and it carries no file counts, because no
    # file was eligible for it and none was read.
    records.extend(link_records(unverified_links))
    return records

@dataclass(frozen=True)
class IncompleteReporting:
    """A tool that gave no verdict for a check we own and does not claim to name every check it evaluated.

    The check is not recorded at all. Calling it ``executed`` would invent a verdict the tool never gave, and calling
    it ``skipped`` would invent the other one - the tool may well have evaluated it. What is true is that its output
    carries no verdict for this check and its output does not claim exhaustiveness, so the check is unknown, and the
    only honest place for that is the report's limitations, where a reader is told which tool left it unknown.
    """

    tool_id: str
    checks: int

    def limitation(self) -> str:
        """The line a reader sees. It claims only what the output shows, never what the tool did internally."""
        noun = "check" if self.checks == 1 else "checks"
        return (f"{self.tool_id}: the tool reported no verdict for {self.checks} registered {noun} and does not claim "
                f"exhaustive reporting, so whether it evaluated them is unknown")


def mark_unreported(records: list[CoverageRecord], rule_ids: set[str],
                    capabilities: dict[str, dict[str, Any]]) -> list[CoverageRecord]:
    """A check a non-exhaustive tool gave no verdict for is left out of the per-check result entirely.

    The tool reported no verdict for this check and does not claim exhaustive reporting, so whether it evaluated the
    check is unknown: recording it as `executed` would invent a verdict, and recording it as `skipped` would invent the
    opposite one. The check is therefore omitted, and the caller carries an :class:`IncompleteReporting` note so the
    report's limitations say which tool left it unknown. Silence from such a tool is not a reason to call a run partial.

    A tool that does claim exhaustive reporting is a different case and keeps the older answer: see
    :func:`penalise_unreported`.
    """
    if not rule_ids:
        return records
    out: list[CoverageRecord] = []
    for rec in records:
        rule_id = (capabilities.get(rec.check_id) or {}).get("rule_id")
        if rec.state == "executed" and rule_id in rule_ids:
            continue  # no verdict, no record: unknown is not executed and not skipped
        out.append(rec)
    return out


def penalise_unreported(records: list[CoverageRecord], rule_ids: set[str],
                        capabilities: dict[str, dict[str, Any]]) -> list[CoverageRecord]:
    """A check an exhaustive tool failed to mention was not evaluated, and the run says so.

    Only a tool whose output contract declares that it names every check it evaluated can support this: silence from
    it is evidence that the check did not run, which is not the same as a clean file, and the record becomes `skipped`
    with the reason, which is what makes the run partial.
    """
    if not rule_ids:
        return records
    out: list[CoverageRecord] = []
    for rec in records:
        rule_id = (capabilities.get(rec.check_id) or {}).get("rule_id")
        if rec.state == "executed" and rule_id in rule_ids:
            out.append(replace(rec, state="skipped",
                               reason="the analyser did not report this check and claims to name every check it "
                                      "evaluated, so it did not evaluate it on the files it read"))
            continue
        out.append(rec)
    return out


#: The four states a coverage row may hold, and the only ones the table accepts.
def unknown_read_tools(tool_scanned: dict[str, list[str] | None] | None) -> set[str]:
    """The tools that ran without saying which files they read.

    A present set - even an empty one - is a measurement; ``None`` is the absence of one (ERR-01). One definition,
    because two readers depend on it: the gap arithmetic below and the per-target rows, which cannot name an unread
    target for a tool that never said what it read.
    """
    return {tool for tool, paths in (tool_scanned or {}).items() if paths is None}


def read_set_is_unknown(tool_id: str | None, tool_scanned: dict[str, list[str] | None] | None) -> bool:
    """Whether this tool's read set is unknown: an explicit ``None``, a tool the map does not mention, or no map.

    A present set - even an empty one - is a measurement (ERR-01). An absent entry is unreported, just like an explicit
    ``None``: a map that does not mention a tool says nothing about what that tool read, so the absence is never read
    as a measured zero or as a shortfall, and callers do not have to supply a key for every executed tool. A map that
    is ``None`` is a caller with no per-tool answer at all, so it says nothing about any tool either: every read set is
    unreported there too, and no call site falls back to the single scanned set the caller passed. A capability with no
    tool behind it has no read set to report, and is not this question.
    """
    if tool_id is None:
        return False
    if tool_scanned is None:
        return True
    return tool_id not in tool_scanned or tool_scanned[tool_id] is None


def measured_gaps(records: list[CoverageRecord], capabilities: dict[str, dict[str, Any]],
                  tool_scanned: dict[str, list[str] | None] | None) -> list[CoverageRecord]:
    """The executed records whose tool read fewer eligible files than it was given, where the tool reports reads.

    A gap is the difference between two counts, and a count needs a read set: a tool that does not report which files
    it read leaves ``reviewed`` at zero without saying it read nothing, so the difference would be an inference from
    silence rather than a finding (ERR-01, ERR-14). A tool that measured zero files of a non-empty eligible set is a
    different record - it says so, in its own state and reason - and it stays a gap.
    """
    return [rec for rec in records
            if rec.state == "executed" and rec.reviewed < rec.eligible
            and not read_set_is_unknown((capabilities.get(rec.check_id) or {}).get("tool_id"), tool_scanned)]


def coverage_rows(capabilities: dict[str, dict[str, Any]], files: list[SnapshotFile],
                  records: list[CoverageRecord], tool_scanned: dict[str, list[str] | None] | None = None,
                  tools: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The ``coverage_records`` rows a run writes: one per check, and one per target when a target went unread.

    A target is what the check was pointed at, not every file it opened. A tree scanner is pointed at the snapshot and
    writes one row for it, carrying the record's own counts. So does a check that did not execute: its verdict is the
    row's verdict, and it is one row because there is one thing to say.

    A tool that reads named files - a lockfile reader - splits into one row per target only when it left one unread.
    That is the case the target column exists for: a run that read two of three lockfiles says which one it did not
    open, with the state ``skipped`` and a reason naming it, instead of leaving an absence that reads as clean. When it
    read every target, the single row against the snapshot says the same thing with fewer rows.

    Nothing here invents a state. The row carries the state the record computed, from COVERAGE_STATES - eight values,
    the same ones the table's CHECK allows - and only the unread target narrows it.

    A link's record is one row and never splits: it is not a check, so there is no target to leave unread, and the row
    carries the record's own verdict and reason against the snapshot (:func:`link_records`).
    """
    tools = tools or {}
    scanned_by_tool = {tool: set(paths) for tool, paths in (tool_scanned or {}).items() if paths is not None}
    unreported_tools = unknown_read_tools(tool_scanned)
    rows: list[dict[str, Any]] = []
    for record in records:
        cap = capabilities.get(record.check_id)
        tool = tools.get((cap or {}).get("tool_id") or "", {})
        tool_id = (cap or {}).get("tool_id")
        targets = coverage_targets(cap, files, record, tool, scanned_by_tool)
        unread = [path for path, read in targets if not read]
        unreported_reads = tool_id in unreported_tools or read_set_is_unknown(tool_id, tool_scanned)
        if record.state != "executed" or not unread or unreported_reads:
            # one row: the record's verdict, and the record's counts, which are the check's numbers
            rows.append({"check_id": record.check_id, "target": ".", "state": record.state, "reason": record.reason,
                         "eligible_count": record.eligible, "reviewed_count": record.reviewed,
                         "config_path": record.config_path})
            continue
        for target, read in targets:
            if read:
                rows.append({"check_id": record.check_id, "target": target, "state": "executed", "reason": None,
                             "eligible_count": 1, "reviewed_count": 1, "config_path": record.config_path})
            else:
                rows.append({"check_id": record.check_id, "target": target, "state": "skipped",
                             "reason": f"{tool_id} did not read {target}", "eligible_count": 1, "reviewed_count": 0,
                             "config_path": record.config_path})
    return rows


def coverage_from_rows(rows: Sequence[Any]) -> dict[str, Any]:
    """The status view of a run's coverage, folded back from the rows the run wrote.

    ``coverage_rows`` writes one row per check with the target ``.`` carrying the check's own verdict, and splits into
    one row per target only when a tool left one unread. Folding is therefore the inverse: the whole row when there is
    one, and otherwise the record the split came from - skipped if any target went unread, with the counts as rows. The
    result has the shape the report body carries, so a client that reads the body and a client that reads status see
    the same numbers.
    """
    by_check: dict[str, list[Any]] = {}
    for row in rows:
        by_check.setdefault(row.check_id, []).append(row)
    records: list[dict[str, Any]] = []
    for check_id in sorted(by_check):
        group = by_check[check_id]
        whole = [row for row in group if row.target == "."]
        if whole:
            row = whole[0]
            state, reason = row.state, row.reason
            eligible, reviewed = row.eligible_count, row.reviewed_count
        else:
            state = "skipped" if any(row.state == "skipped" for row in group) else "executed"
            reason = next((row.reason for row in group if row.reason), None)
            eligible, reviewed = len(group), sum(1 for row in group if row.state == "executed")
        record: dict[str, Any] = {"check_id": check_id, "state": state, "reason": reason,
                                  "eligible_count": eligible, "reviewed_count": reviewed}
        config_path = next((row.config_path for row in group if row.config_path), None)
        if config_path is not None:
            record["config_path"] = config_path
        records.append(record)
    counts: dict[str, int] = {}
    for record in records:
        if is_link_row(record["check_id"]):
            continue  # a link's row is not a check, so it is not in the counts the status view reports (ADR-057)
        counts[record["state"]] = counts.get(record["state"], 0) + 1
    return {"counts": dict(sorted(counts.items())), "records": records}


def coverage_targets(cap: dict[str, Any] | None, files: list[SnapshotFile], record: CoverageRecord,
                     tool: dict[str, Any], scanned_by_tool: dict[str, set[str]]) -> list[tuple[str, bool]]:
    """What this record's check was pointed at, and whether it read it. ``.`` is the snapshot itself.

    A tree scanner lands on the snapshot through the empty-eligible path below rather than through a branch of its own:
    its check declares no applicability, so nothing in the tree is "eligible" for it and the snapshot is the target it
    reports. There used to be a branch here testing ``tool.get("mode") == "source_tree"``, which no record carries - the
    records say ``target_mode`` - so it could never fire. A check that later declares a language or a glob on a tree
    scanner would get per-file rows instead, which is the thing to watch when the runner's scanned-file handling changes.
    """
    if cap is None:  # a framework record or an agent record: the snapshot is what was looked at
        return [(".", record.state == "executed")]
    eligible = sorted(file.path for file in eligible_files(cap, files))
    if not eligible:  # nothing of this kind in the tree: the snapshot is the target that was looked at and found empty
        return [(".", record.state == "executed")]
    read = scanned_by_tool.get(cap.get("tool_id") or "", set())
    return [(path, path in read) for path in eligible]
