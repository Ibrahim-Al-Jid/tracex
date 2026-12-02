"""Worker-side tool dispatch. The worker names a registered tool; the isolated runner does the rest.

No arbitrary commands, no uploaded configs: rules come from the repository ``rules/`` directory only.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tracex.core.limits import Limits, repo_root
from tracex.intelligence.tools.registry import Registry


class ToolFailure(Exception):
    def __init__(self, status: str, detail: str = "") -> None:
        super().__init__(status)
        self.status = status
        self.detail = detail


@dataclass
class ToolResult:
    tool_id: str
    tool_version: str
    status: str
    elapsed_ms: int
    cpu_ms: int
    output_bytes: int
    observations: list[dict[str, Any]] = field(default_factory=list)
    scanned_paths: list[str] = field(default_factory=list)
    config_digest: str = ""


def run_registered_tool(
    reg: Registry, tool_id: str, snapshot_root: Path, rule_pack: str, tool_root: Path, limits: Limits,
    repo: Path | None = None, targets: list[str] | None = None,
) -> ToolResult:
    repo = repo or repo_root()
    if tool_id not in reg.tools:
        raise ToolFailure("unregistered_tool")
    tool = reg.tools[tool_id]
    if tool.get("target_mode") == "explicit_files" and not targets:
        # nothing eligible: say so without starting the tool, never scan the whole tree instead
        return ToolResult(tool_id, tool.get("version", "unknown"), "no_targets", 0, 0, 0)
    runner = repo / "analyzer-runtime" / "runner" / "runner.py"
    with tempfile.TemporaryDirectory(prefix="tx-out-") as out_dir, tempfile.NamedTemporaryFile("w", suffix=".json") as req:
        json.dump(
            {
                "profile": tool["profile"], "tool_id": tool_id, "source_dir": str(snapshot_root),
                "rules_dir": str(repo / "rules" / rule_pack), "output_dir": out_dir, "tool_root": str(tool_root), "targets": targets,
                "limits": {"wall_seconds": limits.analyzer_timeout_seconds, "memory_bytes": limits.analyzer_memory_bytes,
                           "max_processes": limits.analyzer_max_processes},
            },
            req,
        )
        req.flush()
        proc = subprocess.run(  # noqa: S603  (fixed interpreter and runner path, request via file)
            [sys.executable, str(runner), "--request", req.name], capture_output=True, text=True,
            timeout=limits.analyzer_timeout_seconds + 30, check=False,
        )
        try:
            outcome = json.loads(proc.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise ToolFailure("runner_protocol_error") from exc
        if outcome.get("status") != "ok":
            # Keep enough of the runner's own report to diagnose a failure. The tail is the tool's stderr: rule and
            # path names, never source snippets from the scanned archive's content beyond what the tool prints.
            detail = str(outcome.get("error", ""))[:200] or (
                f"exit_code={outcome.get('exit_code')} signal={outcome.get('signal')} elapsed_ms={outcome.get('elapsed_ms')} "
                f"peak_rss_kb={outcome.get('peak_rss_kb')} memory_limit={outcome.get('limits', {}).get('memory_bytes')} "
                f"stderr_tail={str(outcome.get('stderr_tail', ''))[-400:]}")
            raise ToolFailure(str(outcome.get("status")), detail)
        output = Path(out_dir) / tool["output_file"]
        if not output.is_file():
            raise ToolFailure("missing_output")
        data = json.loads(output.read_text(encoding="utf-8"))
        if data.get("errors"):
            raise ToolFailure("tool_reported_errors", f"{len(data['errors'])} errors")
        observations = [_normalize_semgrep(r) for r in data.get("results", [])]
        scanned = [p[len("/work/src/"):] if p.startswith("/work/src/") else p
                   for p in data.get("paths", {}).get("scanned", [])]
    return ToolResult(tool_id, outcome["tool_version"], "ok", outcome["elapsed_ms"], outcome["cpu_ms"],
                      outcome["output_bytes"], observations, scanned)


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
