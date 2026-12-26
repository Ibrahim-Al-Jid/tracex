"""Which checks apply to a snapshot, which files are analysed, and why anything is left out.

Deterministic and offline. Every inapplicable check and every excluded file gets a stable reason code, so a
report says what was not looked at instead of implying a clean result (Blueprint 04 'Planning and capability
registry', REQ-025). The scanner never decides this: targets are named explicitly to the tool, so a
``.semgrepignore`` or a ``nosemgrep`` comment inside the uploaded repository cannot change the outcome.

Framework detection here reads package.json files and import statements. R1.2's code index can replace it with
indexed imports later; the reason codes and the plan shape are meant to stay.

The second half of the module turns the plan into what one tool run receives: which tools run, which checks they carry,
and the rule files for each. That is preparation, not authority: the engine registry decides what a check is and which
files it can read, the plan above decides what is applicable for this snapshot, and the functions at the end only join
those two answers. They sit here so they can be read and tested without a job, a lease or a transaction.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any

from tracex.core.limits import repo_root
from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.catalog import ANY_LANGUAGE, Registry
from tracex.deterministic.vocabulary import ecosystems, languages

#: The support states a scan does not plan. `planned` is a check the catalogue names and the engine cannot run yet;
#: `unsupported` is one it has withdrawn. Everything from `implemented` up is planned, so the exclusion is named here
#: rather than written as "anything below implemented", which would quietly drop a state added later.
UNPLANNED_STATES = ("planned", "unsupported")
MAX_READ_BYTES = 2 * 1024 * 1024  # a larger source file is still analysed; it is just not read for import detection
MINIFIED = re.compile(r"\.min\.(js|mjs|cjs)$", re.IGNORECASE)
#: How many paths one gap clause names, and the ceiling on that clause in characters. A reason can carry two of these
#: clauses after the sentence that states the answer, so the bound is on one clause and not on the whole reason; the
#: ceiling is what keeps one long path from growing the sentence a path at a time (UNC-06).
NAMED_GAP_PATHS = 3
GAP_CLAUSE_CHARS = 240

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
    if ecosystems().dependency_dirs.intersection(pure.parts[:-1]):
        return EXCL_DEPENDENCY_DIR
    if MINIFIED.search(pure.name):
        return EXCL_MINIFIED
    return None


def _gap_subject(shown: Sequence[str], total: int, noun: str) -> str:
    """The subject of a gap sentence: the paths it may name, then how many it does not."""
    if not shown:
        return f"{total} {noun}{'s' if total > 1 else ''}"
    rest = total - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest else "")


def _gap_clause(paths: Sequence[str], noun: str, template: str) -> str:
    """One sentence about unread paths, bounded to NAMED_GAP_PATHS paths and GAP_CLAUSE_CHARS characters.

    The ceiling is measured on what a reader sees: `template` is formatted with the subject and the result is the whole
    sentence, so neither a large tree nor a long path can grow it. Whatever is left out is counted rather than listed,
    and the template carries no threshold and no mechanism: it says what was not read and what that leaves out.
    """
    shown: list[str] = []
    for path in paths[:NAMED_GAP_PATHS]:
        candidate = [*shown, path]
        if len(template.format(subject=_gap_subject(candidate, len(paths), noun))) > GAP_CLAUSE_CHARS:
            break  # a path too long to name on its own leaves the subject counting instead
        shown = candidate
    return template.format(subject=_gap_subject(shown, len(paths), noun))


def file_matches(capability: dict[str, Any], file: Any) -> bool:
    path = PurePosixPath(file.path)
    if exclusion_reason(file.path) is not None:
        return False
    applicability = capability.get("applicability", {})
    names = applicability.get("requires_any_file_named", [])
    if names:
        return path.name in names
    languages = applicability.get("requires_languages", capability.get("languages", []))
    globs = applicability.get("requires_any_file_matching", [])
    path_globs = applicability.get("requires_any_path_matching", [])
    # ANY_LANGUAGE is the token a check that reads every file uses (a secrets or misconfiguration scanner). It is a
    # language list entry, so it is honoured here rather than spelled around in each capability: a check that means
    # "every file" and a planner that only knows language names would silently never apply, which is the worst of both.
    # The token itself is declared, and checked, where a capability record's shape is defined: the registry.
    any_language = ANY_LANGUAGE in languages
    return ((any_language or file.language in languages)
            and (not globs or any(fnmatch(path.name, glob) for glob in globs))
            and (not path_globs or any(fnmatch(file.path, glob) or fnmatch(file.path, "*/" + glob) for glob in path_globs)))


def _declared_packages(root: Path, paths: list[str]) -> tuple[set[str], list[str]]:
    """The packages the project declares, and the manifests this planner could not read.

    The two are answered separately on purpose. A manifest that cannot be read declares nothing we can see, which is not
    the same as a project that declares nothing: the first means the planner's evidence is incomplete, and a check whose
    dependency it cannot find must say that rather than report the dependency absent (UNC-06).
    """
    found: set[str] = set()
    unreadable: list[str] = []
    for p in paths:
        if PurePosixPath(p).name != "package.json":
            continue
        try:
            doc = json.loads((root / p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable.append(p)
            continue
        if isinstance(doc, dict):
            for key in ecosystems().dependency_keys:
                if isinstance(doc.get(key), dict):
                    found.update(str(k) for k in doc[key])
    return found, sorted(unreadable)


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


def plan_scan(reg: Registry, files: list[Any], root: Path, modules: set[str] | None = None) -> ScanPlan:
    """``files`` are snapshot files (path, language). Returns targets, exclusions and per-capability dispositions."""
    plan = ScanPlan()
    analysable: list[Any] = []
    for f in sorted(files, key=lambda x: x.path):
        if f.language not in languages().analysed:
            continue  # not a source language TraceX analyses: out of scope, not an exclusion
        why = exclusion_reason(f.path)
        if why:
            plan.exclusions.append({"path": f.path, "reason": why})
        else:
            analysable.append(f)
    # The project's declared dependencies, which a dependency check is applicable on. It is a different set from the
    # languages a capability names, and the two were the same variable name until a check could no longer be found by
    # the package it needs (TX-041): the loop below rebound this one to the capability's languages, so `d in declared`
    # compared a package against a list of languages and every dependency check reported not_applicable with a reason
    # that named the package it had just failed to see.
    project_packages, unreadable_manifests = _declared_packages(root, [f.path for f in files if exclusion_reason(f.path) is None])
    wanted = {d for c in reg.capabilities.values() for d in c.get("applicability", {}).get("requires_any_dependency", [])}
    imported = {specifier.split(".", 1)[0] for specifier in modules or ()}
    for f in analysable:
        if f.language != "python" and wanted - imported:
            imported |= _imported(root, f.path, wanted - imported)
    #: The evidence the dependency answer below did not read, named so that answer does not read as a statement about
    #: the whole project (UNC-06): a manifest the planner did not open, and a file it did not read for imports. Both are
    #: the same defect as an unreadable manifest - a dependency called absent on evidence nobody read - and both are
    #: named rather than turned into a different state, because the answer for the rest of the tree is still correct.
    unread_manifests = sorted({f.path for f in files
                               if PurePosixPath(f.path).name == "package.json" and exclusion_reason(f.path) is not None})
    unread_imports = sorted({f.path for f in analysable if f.language != "python" and f.size > MAX_READ_BYTES})
    targets: set[str] = set()
    vocabulary = languages()
    read_only = set(vocabulary.declared) - set(vocabulary.analysed) - {ANY_LANGUAGE}
    for cap_id, cap in sorted(reg.capabilities.items()):
        if cap.get("support_state") in UNPLANNED_STATES:
            # A check the catalogue has not implemented, or has withdrawn, is not planned at all (REQ-025). Leaving it to
            # the applicability rules below would have made it "not_applicable" with a reason about languages or
            # packages, which says the check was considered and found inapplicable rather than that it cannot run.
            continue
        app = cap.get("applicability", {})
        named = app.get("requires_any_file_named", [])
        cap_languages = set(app.get("requires_languages", cap.get("languages", [])))
        # A check that names a format the scanner reads but does not analyse - a Dockerfile, a Terraform file - is
        # planned against the snapshot files carrying that format. The analysed-source list decides what the source
        # scanner is pointed at and what a model request may contain, not which files a check may read (step 1.1).
        reads_every_file = ANY_LANGUAGE in cap_languages
        candidates = files if named or cap_languages & read_only or reads_every_file else analysable
        eligible = tuple(file.path for file in candidates if file_matches(cap, file))
        deps = app.get("requires_any_dependency", [])
        missing = app.get("when_missing", {})
        if not eligible:
            if missing.get("state") == "skipped":
                plan.capabilities[cap_id] = CapabilityPlan(cap_id, "skipped", missing["reason"], ())
            else:
                plan.capabilities[cap_id] = CapabilityPlan(
                    cap_id, "not_applicable", app.get("not_applicable_reason", NA_NO_LANGUAGE), ())
        elif deps and not any(d in project_packages or d in imported for d in deps):
            if unreadable_manifests:
                # The planner could not read a manifest, so it cannot say the dependency is absent. The check is skipped
                # with the evidence gap named rather than recorded not_applicable on an answer nobody could give.
                plan.capabilities[cap_id] = CapabilityPlan(
                    cap_id, "skipped",
                    f"{', '.join(unreadable_manifests)} could not be read, so whether "
                    f"{' or '.join(deps)} is declared could not be established", ())
            else:
                absent_dependency = f"{' or '.join(deps)} is neither declared in a package.json nor imported by a source file"
                gaps = []
                if unread_manifests:
                    many = len(unread_manifests) > 1
                    gaps.append(_gap_clause(
                        unread_manifests, "manifest",
                        f"{{subject}} {'were' if many else 'was'} not read because "
                        f"{'they are' if many else 'it is'} in an excluded directory"))
                if unread_imports:
                    many = len(unread_imports) > 1
                    gaps.append(_gap_clause(
                        unread_imports, "file",
                        f"{{subject}} {'were' if many else 'was'} not read, so "
                        f"{'their' if many else 'its'} imports are not part of this answer"))
                if gaps:
                    absent_dependency += "; the evidence is incomplete: " + "; ".join(gaps)
                plan.capabilities[cap_id] = CapabilityPlan(cap_id, "not_applicable", absent_dependency, ())
        else:
            plan.capabilities[cap_id] = CapabilityPlan(cap_id, "applicable", None, eligible)
            if cap.get("tool_id") == "semgrep":
                targets.update(eligible)  # the source scanner's explicit targets; other tools read the files themselves
    plan.targets = sorted(targets)
    return plan


def assemble_rule_dir(reg: Registry, check_ids: Sequence[str], dest: Path, repo: Path | None = None) -> Path:
    """The rule directory one tool run receives: one folder per check, holding the rules that check owns.

    A check owns its rule files now (``catalog/checks/<id>/rules/``), so a run gets exactly the rules it can use
    instead of a whole pack. The set comes from the plan, so the same applicable checks always produce the same
    directory, and a rule that changes is the only file that changes in it.
    """
    repo = repo or repo_root()
    dest.mkdir(parents=True, exist_ok=True)
    for check_id in sorted(set(check_ids)):
        cap = reg.capabilities.get(check_id)
        if cap is None:
            continue
        target = dest / check_id
        declared = cap.get("rules") or {}
        if declared:
            # A moved check declares every file it owns, config included, and the folder it sits in holds them. The
            # record is the list: whatever the check ships is what the run receives, so a config file reaches the tool
            # the same way a rule does instead of living in a directory that outlives the check.
            for name in sorted(declared):
                source = repo / "catalog" / "checks" / check_id / "rules" / name
                if not source.is_file():
                    continue
                target.mkdir(exist_ok=True)
                shutil.copyfile(source, target / name)
            continue
        owned = [rule for rule in reg.rules.values() if rule.get("check") == check_id and not rule.get("builtin")]
        if not owned:  # a check that has not moved yet: the one rule file its record names
            rule = reg.rules.get(cap.get("rule_id") or "")
            owned = [] if rule is None or rule.get("builtin") else [rule]
        for rule in owned:
            target.mkdir(exist_ok=True)
            shutil.copyfile(repo / rule["file"], target / Path(rule["file"]).name)
    return dest


def rule_checks(reg: Registry, plan: ScanPlan, tool_id: str) -> list[str]:
    """The checks whose rules this tool run needs: those the plan calls applicable, all of the tool's when none is."""
    applicable = [cid for cid, check in plan.capabilities.items()
                  if check.state == "applicable" and reg.capabilities[cid]["tool_id"] == tool_id]
    if applicable:
        return sorted(applicable)
    # Nothing applied, but the tool still runs (its other checks, or the source scan itself): give it the rules of
    # every check it runs, so a rule is never dropped from a run because the plan had nothing eligible for it.
    return sorted(cid for cid, cap in reg.capabilities.items() if cap["tool_id"] == tool_id)


def tools_to_run(reg: Registry, files: list[SnapshotFile]) -> list[str]:
    """A tool runs when at least one of its capabilities has a file it could check; never run for nothing.

    The scan plan decides what each check reports. It must not decide whether a tool reads the tree at all: a
    capability whose files are there but whose dependency is not declared still leaves the scanner with work
    (its other checks, and the source scan itself). Selecting on the plan state instead skipped the source
    scan for any project without a manifest, which is a coverage loss, so selection is by file eligibility.
    """
    return sorted({cap["tool_id"] for cap in reg.capabilities.values() if any(file_matches(cap, file) for file in files)})
