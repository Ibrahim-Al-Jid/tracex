"""One parser per tool: the runner's answer becomes observations, or a list of notes saying why not.

Each parser keeps its tool's own meanings: a Semgrep match, an OSV advisory, an internal check, a Gitleaks finding and
a Trivy result are different shapes and are validated on their own terms before anything is accepted.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from tracex.intelligence.tools.failure import NON_FATAL_TOOL_ERRORS, ToolFailure

log = logging.getLogger(__name__)


def _entry_type(entry: dict[str, Any]) -> str | None:
    kind = entry.get("type")
    if isinstance(kind, list) and kind:
        kind = kind[0]  # Semgrep writes some types as [name, details]
    return kind if isinstance(kind, str) else None


def _tool_error_notes(tool_id: str, errors: Any) -> list[str]:
    """The limitations for a tool's "errors" list, or ToolFailure when any entry is not explicitly non-fatal."""
    if not errors:
        return []
    if not isinstance(errors, list):
        raise ToolFailure("tool_reported_errors", "errors is not a list", tool=tool_id)
    notes: list[str] = []
    for entry in errors:
        kind = _entry_type(entry) if isinstance(entry, dict) else None
        if kind is None or (tool_id, kind, str(entry.get("level"))) not in NON_FATAL_TOOL_ERRORS:
            raise ToolFailure("tool_reported_errors", f"{len(errors)} errors", tool=tool_id)
        path = _strip_src(str(entry.get("path") or "an unknown file"))
        what = "could not be fully parsed" if kind == "PartialParsing" else "timed out in a rule"
        notes.append(f"{tool_id}: {path} {what}, so it was not fully analysed ({kind}, level {entry['level']})")
    return sorted(set(notes))


def _strip_src(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path


def _semgrep(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    return ([_normalize_semgrep(r) for r in data.get("results", [])],
            [_strip_src(p) for p in data.get("paths", {}).get("scanned", [])])


def _osv(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per (lockfile, package version, advisory group). Aliases of one advisory are one group."""
    observations: list[dict[str, Any]] = []
    scanned: list[str] = []
    for res in data.get("results", []):
        path = _strip_src(str(res.get("source", {}).get("path", "")))
        if "node_modules" in path.split("/"):
            continue  # vendored copies are not the project's own inventory
        scanned.append(path)
        for pkg in res.get("packages", []):
            info = pkg["package"]
            ecosystem = info["ecosystem"]
            if ecosystem not in ("npm", "PyPI"):
                continue
            vulns = {v["id"]: v for v in pkg.get("vulnerabilities", [])}
            for group in pkg.get("groups", []):
                ids = sorted(group.get("ids", []))
                if not ids or ids[0] not in vulns:
                    continue
                observations.append({
                    "kind": "dependency_advisory", "rule_id": f"osv.{ecosystem.lower()}.advisory-match",
                    "weakness_id": "WK-002",
                    "locator": {"path": path, "package": info["name"], "version": info["version"],
                                "ecosystem": info["ecosystem"], "advisory_id": ids[0]},
                    "identity": f"{info['ecosystem']}:{info['name']}@{info['version']}|{ids[0]}",
                    "payload": {"aliases": sorted(set(group.get("aliases", [])) - {ids[0]}),
                                "max_severity": group.get("max_severity")},
                })
    observations.sort(key=lambda o: (o["locator"]["path"], o["identity"]))
    return observations, sorted(set(scanned))


def _internal(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    observations = [{"kind": "rule_match", "rule_id": r["check_id"], "weakness_id": None,
                     "locator": {"path": r["path"], "start_line": r["start"], "end_line": r["end"]}}
                    for r in data.get("results", [])]
    return observations, list(data.get("scanned", []))


def _gitleaks(data: Any, tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per reported secret, carrying where it is and which rule found it, and never the secret.

    Gitleaks reports a list rather than an object, and each entry carries the matched text, the secret and often the
    author and email from a commit. None of that reaches a finding: the locator is a path, a line range and the rule,
    and the payload is empty on purpose, so a secret cannot leave the sandbox inside an observation or a report. The
    tool is also run with --redact; this is the second lock on the same door.
    """
    if not isinstance(data, list):
        raise ToolFailure("tool_reported_unexpected_output", "gitleaks output is not a list", tool="gitleaks")
    observations: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry is not an object", tool="gitleaks")
        rule = entry.get("RuleID")
        path = entry.get("File")
        if not isinstance(rule, str) or not rule or not isinstance(path, str) or not path:
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry has no rule or path", tool="gitleaks")
        # The rule a capability ships is namespaced by its tool: gitleaks reports `aws-access-token`, the registry knows
        # `gitleaks.aws-access-token`. An unprefixed id is an unregistered check, which the boundary drops, so a finding
        # would be found and never published. Trivy's normaliser writes its id the same way.
        rule_id = f"gitleaks.{rule}"
        observations.append({
            "kind": "secret_match", "rule_id": rule_id, "weakness_id": None,
            "locator": {"path": _strip_src(path), "start_line": entry.get("StartLine"),
                        "end_line": entry.get("EndLine")},
            "identity": f"{_strip_src(path)}|{rule_id}|{entry.get('StartLine')}",
            "payload": {},
        })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Gitleaks reports what it found, not what it read, so the scanned list is empty rather than guessed.
    return observations, []


def _trivy(data: Any, tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per failing misconfiguration, with the file and the lines the check read.

    Trivy's report carries the check id, a title, a severity and the cause metadata, and it can carry the lines it read.
    A finding needs the file, the check and the line: the lines themselves stay in the sandbox, because the point of the
    finding is that a person opens the file, not that the product republishes it. Only checks a capability ships map to
    a rule id; anything else keeps its own id and is dropped at the registry boundary, which is the existing rule for an
    unknown rule.
    """
    if not isinstance(data, dict):
        raise ToolFailure("tool_reported_unexpected_output", "trivy output is not an object", tool="trivy")
    observations: list[dict[str, Any]] = []
    for result in data.get("Results") or []:
        if not isinstance(result, dict):
            raise ToolFailure("tool_reported_unexpected_output", "trivy result is not an object", tool="trivy")
        target = _strip_src(str(result.get("Target", "")))
        for found in result.get("Misconfigurations") or []:
            if not isinstance(found, dict) or found.get("Status") != "FAIL":
                continue
            check = found.get("ID")
            if not isinstance(check, str) or not check or not target:
                raise ToolFailure("tool_reported_unexpected_output", "trivy finding has no check or target", tool="trivy")
            cause = found.get("CauseMetadata") or {}
            observations.append({
                "kind": "misconfiguration", "rule_id": (tool.get("check_ids") or {}).get(check, f"trivy.{check.lower()}"),
                "weakness_id": None,
                "locator": {"path": target, "start_line": cause.get("StartLine"), "end_line": cause.get("EndLine")},
                "identity": f"{target}|{check}|{cause.get('StartLine')}",
                "payload": {"check": check, "title": found.get("Title"), "severity": found.get("Severity")},
            })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Trivy lists the files it found something in, not the files it read, so the scanned list stays empty.
    return observations, []


# One normalizer per registered tool: raw tool output -> (observations, scanned paths). The pipeline never sees raw output.
NORMALIZERS: dict[str, Callable[[Any, dict[str, Any]], tuple[list[dict[str, Any]], list[str]]]] = {
    "semgrep": _semgrep, "osv-scanner": _osv, "internal-checks": _internal, "gitleaks": _gitleaks, "trivy": _trivy,
}


def _normalize_semgrep(result: dict[str, Any]) -> dict[str, Any]:
    check_id = result["check_id"]
    rule_id = check_id[check_id.index("tracex."):] if "tracex." in check_id else check_id
    path = result["path"]
    if path.startswith("/work/src/"):
        path = path[len("/work/src/"):]
    return {
        "kind": "rule_match",
        "rule_id": rule_id,
        "weakness_id": result.get("extra", {}).get("metadata", {}).get("weakness_id"),
        "locator": {"path": path, "start_line": result["start"]["line"], "end_line": result["end"]["line"]},
    }
