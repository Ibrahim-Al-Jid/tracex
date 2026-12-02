"""Which checks apply to a snapshot, which files are analysed, and why anything is left out.

Deterministic and offline. Every inapplicable check and every excluded file gets a stable reason code, so a
report says what was not looked at instead of implying a clean result (Blueprint 04 'Planning and capability
registry', REQ-025). The scanner never decides this: targets are named explicitly to the tool, so a
``.semgrepignore`` or a ``nosemgrep`` comment inside the uploaded repository cannot change the outcome.

Framework detection here reads package.json files and import statements. R1.2's code index can replace it with
indexed imports later; the reason codes and the plan shape are meant to stay.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any

from tracex.intelligence.tools.registry import Registry

MAX_READ_BYTES = 2 * 1024 * 1024  # a larger source file is still analysed; it is just not read for import detection
DEP_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
MINIFIED = re.compile(r"\.min\.(js|mjs|cjs)$", re.IGNORECASE)

# reason codes: stable, machine-readable, shown in coverage and exclusions
EXCL_DEPENDENCY_DIR = "dependency_directory"
EXCL_MINIFIED = "minified_bundle"
NA_NO_LANGUAGE = "no files in a supported language"


@dataclass(frozen=True)
class CapabilityPlan:
    capability_id: str
    state: str  # "applicable", "not_applicable" or "skipped" (a documented skip, e.g. no lockfile)
    reason: str | None
    eligible: tuple[str, ...]  # paths this check should read


@dataclass
class ScanPlan:
    targets: list[str] = field(default_factory=list)
    exclusions: list[dict[str, str]] = field(default_factory=list)  # {"path", "reason"}, sorted by path
    capabilities: dict[str, CapabilityPlan] = field(default_factory=dict)


def exclusion_reason(path: str) -> str | None:
    pure = PurePosixPath(path)
    if "node_modules" in pure.parts[:-1]:
        return EXCL_DEPENDENCY_DIR
    if MINIFIED.search(pure.name):
        return EXCL_MINIFIED
    return None


def _declared_packages(root: Path, paths: list[str]) -> set[str]:
    found: set[str] = set()
    for p in paths:
        if PurePosixPath(p).name != "package.json":
            continue
        try:
            doc = json.loads((root / p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # unreadable or malformed package.json declares nothing
        if isinstance(doc, dict):
            for key in DEP_KEYS:
                if isinstance(doc.get(key), dict):
                    found.update(str(k) for k in doc[key])
    return found


def _imported(root: Path, path: str, modules: set[str]) -> set[str]:
    try:
        with (root / path).open("rb") as fh:
            text = fh.read(MAX_READ_BYTES).decode("utf-8", "replace")
    except OSError:
        return set()
    hits = set()
    for m in modules:
        q = re.escape(m)
        if re.search(rf"""(require\(\s*|from\s+|import\s+)(['"]){q}\2""", text):
            hits.add(m)
    return hits


def plan_scan(reg: Registry, files: list[Any], root: Path) -> ScanPlan:
    """``files`` are snapshot files (path, language). Returns targets, exclusions and per-capability dispositions."""
    plan = ScanPlan()
    analysable: list[Any] = []
    for f in sorted(files, key=lambda x: x.path):
        if f.language not in ("javascript", "typescript"):
            continue  # not a source language TraceX analyses: out of scope, not an exclusion
        why = exclusion_reason(f.path)
        if why:
            plan.exclusions.append({"path": f.path, "reason": why})
        else:
            analysable.append(f)
    declared = _declared_packages(root, [f.path for f in files if exclusion_reason(f.path) is None])
    wanted = {d for c in reg.capabilities.values() for d in c.get("applicability", {}).get("requires_any_dependency", [])}
    imported: set[str] = set()
    for f in analysable:
        if wanted - imported:
            imported |= _imported(root, f.path, wanted - imported)
    targets: set[str] = set()
    for cap_id, cap in sorted(reg.capabilities.items()):
        app = cap.get("applicability", {})
        named = app.get("requires_any_file_named", [])
        langs = set(app.get("requires_languages", cap.get("languages", [])))
        globs = app.get("requires_any_file_matching", [])
        if named:
            # a capability that names its files (lockfiles, package.json) is not a source-file check: it is eligible
            # when one of those files is in the snapshot, and it never adds a target to a source scanner
            eligible = tuple(f.path for f in files
                             if PurePosixPath(f.path).name in named and "node_modules" not in PurePosixPath(f.path).parts)
        else:
            eligible = tuple(
                f.path for f in analysable
                if f.language in langs and (not globs or any(fnmatch(PurePosixPath(f.path).name, g) for g in globs)))
        deps = app.get("requires_any_dependency", [])
        missing = app.get("when_missing", {})
        if not eligible:
            if missing.get("state") == "skipped":
                plan.capabilities[cap_id] = CapabilityPlan(cap_id, "skipped", missing["reason"], ())
            else:
                plan.capabilities[cap_id] = CapabilityPlan(
                    cap_id, "not_applicable", app.get("not_applicable_reason", NA_NO_LANGUAGE), ())
        elif deps and not any(d in declared or d in imported for d in deps):
            plan.capabilities[cap_id] = CapabilityPlan(
                cap_id, "not_applicable", f"{' or '.join(deps)} is neither declared in a package.json nor imported by a source file", ())
        else:
            plan.capabilities[cap_id] = CapabilityPlan(cap_id, "applicable", None, eligible)
            if cap.get("tool_id") == "semgrep":
                targets.update(eligible)  # the source scanner's explicit targets; other tools read the files themselves
    plan.targets = sorted(targets)
    return plan
