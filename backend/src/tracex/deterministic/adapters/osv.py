"""OSV-Scanner: one finding per lockfile, package version and advisory group.

An advisory is a property of a package version, so the location is the lockfile and there is no line: the schema allows
a path without a line for exactly this case, and the adapter does not invent one. Aliases of one advisory are one group
in the tool's own output and stay one finding here.
"""

from __future__ import annotations

from tracex.deterministic.adapters.base import (
    Adapter,
    AdapterRefused,
    AdapterResult,
    Discarded,
    RunContext,
    Unmapped,
    build_finding,
    load_json,
    payload_hash,
)


class OsvAdapter(Adapter):
    tool_id = "osv-scanner"
    tool_version = "2.7.1"
    tested_versions = ("2.7.1",)
    cannot_express = (
        "whether a vulnerable code path is reachable: that is a property of the code, not of the lockfile",
        "a line inside the lockfile, because it reports the file rather than the entry",
        "an ecosystem the offline snapshot does not carry",
    )

    def convert(self, payload: bytes, context: RunContext) -> AdapterResult:
        data = load_json(payload, tool_id=self.tool_id)
        if not isinstance(data, dict):
            raise AdapterRefused("malformed", "osv-scanner output is not an object")
        findings, unmapped, discarded, scanned = [], [], [], []
        received = 0
        for result_index, result in enumerate(data.get("results") or []):
            if not isinstance(result, dict):
                continue
            path = _relative(str((result.get("source") or {}).get("path") or ""))
            vendored = "node_modules" in path.split("/")
            if path and not vendored:
                scanned.append(path)
            for package_index, package in enumerate(result.get("packages") or []):
                info = (package or {}).get("package") or {}
                name, version = info.get("name"), info.get("version")
                ecosystem = info.get("ecosystem")
                for group_index, group in enumerate((package or {}).get("groups") or []):
                    ref = f"results[{result_index}].packages[{package_index}].groups[{group_index}]"
                    received += 1
                    ids = sorted(group.get("ids") or []) if isinstance(group, dict) else []
                    if not path:
                        # A result with no lockfile path has no locator: it is counted, never dropped quietly.
                        discarded.append(Discarded(ref, "no path, so the locator cannot resolve"))
                        continue
                    if vendored:
                        # Vendored copies are not the project's own inventory, so the whole file is out of scope.
                        discarded.append(Discarded(ref, "vendored copy under node_modules"))
                        continue
                    if not isinstance(name, str) or not isinstance(version, str):
                        discarded.append(Discarded(ref, "the group names no package version"))
                        continue
                    if ecosystem not in ("npm", "PyPI"):
                        discarded.append(Discarded(ref, f"ecosystem {ecosystem} is not in the offline snapshot"))
                        continue
                    if not ids:
                        unmapped.append(Unmapped(ref, payload_hash(group), "the group names no advisory"))
                        continue
                    findings.append(build_finding(
                        context,
                        key=f"{ecosystem}:{name}@{version}|{ids[0]}",
                        weakness_id=self.weaknesses.get(f"osv.{ecosystem}.advisory-match"),
                        path=path,
                        tool_id=self.tool_id,
                        tool_version=self.tool_version,
                        rule_id=f"osv.{str(ecosystem).lower()}.advisory-match",
                        ruleset="osv",
                        severity_hint=group.get("max_severity") if isinstance(group, dict) else None,
                        raw_ref=ref,
                        limitations=(f"package {name}@{version} ({ecosystem}), advisory {ids[0]}",),
                    ))
        return AdapterResult(findings=tuple(findings), received=received, unmapped=tuple(unmapped),
                             discarded=tuple(discarded), scanned=tuple(sorted(set(scanned))))


def _relative(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path
