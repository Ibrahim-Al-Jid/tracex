"""OSV-Scanner: one observation per lockfile, package version and advisory group."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.normalizers.common import _strip_src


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
