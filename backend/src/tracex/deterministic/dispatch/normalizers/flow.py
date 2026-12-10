"""Request-to-sink flow checks: one observation per flow the predicate proved, plus the files it read."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.normalizers.common import _strip_src
from tracex.deterministic.dispatch.normalizers.contract import ToolOutput


def _flow(data: dict[str, Any], tool: dict[str, Any]) -> ToolOutput:
    """One observation per flow the predicate proved, and the files it actually read.

    ``scanned`` is what the checker parsed, so a file it could not parse is absent here; the checker names those files
    in ``errors``, which the runner turns into a coverage limitation. The paths come out of the sandbox in the same
    shape the other tools' do, relative to the snapshot root.
    """
    results = data.get("results", [])
    observations = [{"kind": "rule_match", "rule_id": r["check_id"], "weakness_id": None,
                     "locator": {"path": _strip_src(r["path"]), "start_line": r["start"], "end_line": r["end"]}}
                    for r in results]
    return ToolOutput(observations=observations, scanned=[_strip_src(p) for p in data.get("scanned", [])],
                      reported=len(results))
