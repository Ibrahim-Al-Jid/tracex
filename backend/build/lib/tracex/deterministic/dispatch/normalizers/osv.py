"""OSV-Scanner: one observation per lockfile, package version and advisory group."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import Exclusion, ToolOutput


def _osv(data: dict[str, Any], tool: dict[str, Any]) -> ToolOutput:
    """One observation per (lockfile, package version, advisory group). Aliases of one advisory are one group."""
    rules: dict[str, str] = tool.get("builtin_rules") or {}
    observations: list[dict[str, Any]] = []
    scanned: list[str] = []
    vendored = ecosystems = unreadable = 0
    for res in data.get("results", []):
        path = _strip_src(str(res.get("source", {}).get("path", "")))
        if "node_modules" in path.split("/"):
            # vendored copies are not the project's own inventory, and every group under one is left out with it
            vendored += sum(len(pkg.get("groups", [])) for pkg in res.get("packages", []))
            continue
        scanned.append(path)
        for pkg in res.get("packages", []):
            info = pkg["package"]
            ecosystem = info["ecosystem"]
            rule_id = f"osv.{ecosystem.lower()}.advisory-match"
            if rule_id not in rules:
                # the tool record is the list of ecosystems this output is mapped for; one without a rule is reported
                # as an exclusion rather than dropped, so a snapshot added without a capability cannot vanish
                ecosystems += len(pkg.get("groups", []))
                continue
            vulns = {v["id"]: v for v in pkg.get("vulnerabilities", [])}
            for group in pkg.get("groups", []):
                ids = sorted(group.get("ids", []))
                if not ids or ids[0] not in vulns:
                    unreadable += 1
                    continue
                observations.append({
                    "kind": "dependency_advisory", "rule_id": rule_id,
                    "weakness_id": rules[rule_id],
                    "locator": {"path": path, "package": info["name"], "version": info["version"],
                                "ecosystem": info["ecosystem"], "advisory_id": ids[0]},
                    "identity": f"{info['ecosystem']}:{info['name']}@{info['version']}|{ids[0]}",
                    "payload": {"aliases": sorted(set(group.get("aliases", [])) - {ids[0]}),
                                "max_severity": group.get("max_severity")},
                })
    observations.sort(key=lambda o: (o["locator"]["path"], o["identity"]))
    exclusions = [Exclusion(reason, count, detail) for reason, count, detail in (
        ("vendored_copy", vendored, "advisory groups in installed copies under node_modules"),
        ("unsupported_ecosystem", ecosystems, "advisory groups in an ecosystem no capability reads"),
        ("advisory_without_record", unreadable, "advisory groups whose own record the tool did not include"),
    ) if count]
    return ToolOutput(observations=observations, scanned=sorted(set(scanned)),
                      reported=len(observations) + sum(e.count for e in exclusions), exclusions=exclusions)
