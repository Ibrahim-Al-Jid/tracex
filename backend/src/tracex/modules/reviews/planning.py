"""What a run hands the analyzer: which tools run, which checks they carry, and the rule files for each.

Detection planning is preparation, not authority. The engine registry decides what a check is and which files it can
read; :mod:`tracex.intelligence.tools.applicability` decides what the plan calls applicable for this snapshot; this
module turns those two answers into the arguments one tool run receives. Keeping it out of the pipeline means the
planning can be read, and tested, without a job, a lease or a transaction.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.intelligence.tools.applicability import ScanPlan
from tracex.intelligence.tools.registry import Registry
from tracex.modules.ingestion.snapshot import SnapshotFile
from tracex.modules.reviews.coverage import eligible_files


def assemble_rule_dir(reg: Registry, check_ids: Sequence[str], dest: Path, repo: Path | None = None) -> Path:
    """The rule directory one tool run receives: one folder per check, holding the rules that check owns.

    A check owns its rule files now (``engine/checks/<id>/rules/``), so a run gets exactly the rules it can use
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
                source = repo / "engine" / "checks" / check_id / "rules" / name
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
    return sorted({cap["tool_id"] for cap in reg.capabilities.values() if eligible_files(cap, files)})
