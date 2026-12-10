"""Adapters: the only code that reads a tool's own output, one module per tool at one pinned version."""

from __future__ import annotations

import json
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.adapters.ast_grep import AstGrepAdapter
from tracex.deterministic.adapters.base import Adapter, AdapterRefused, AdapterResult, Discarded, RunContext, Unmapped
from tracex.deterministic.adapters.gitleaks import GitleaksAdapter
from tracex.deterministic.adapters.internal_checks import InternalChecksAdapter
from tracex.deterministic.adapters.osv import OsvAdapter
from tracex.deterministic.adapters.semgrep import SemgrepAdapter
from tracex.deterministic.adapters.trivy import TrivyAdapter


def _map(tool_id: str, field: str, root: Path | None = None) -> dict[str, str]:
    """The catalogue's own check-to-rule map for a tool, read from its definition rather than restated here.

    Two tools need one: Trivy ships its own bundled checks, so ``check_ids`` says which of them a capability covers,
    and the internal checks carry ``builtin_rules``. An adapter built without its map keeps every tool id for itself
    and is dropped at the registry boundary, which is how a wired adapter comes to produce nothing.
    """
    path = (root or repo_root()) / "catalog" / "tools" / f"{tool_id}.json"
    if not path.is_file():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")).get(field) or {})


def _weaknesses(root: Path | None = None) -> dict[str, str]:
    """The catalogue's rule-id-to-weakness map, read from the check records rather than restated per adapter.

    Every check record names the rule it ships and the weakness it proves. Handing the whole map to every adapter is
    what lets two tools reporting one weakness compute one finding id, which is the only way ``merge_reports`` can put
    both reporters on one finding.
    """
    out: dict[str, str] = {}
    for record in sorted((root or repo_root()).glob("catalog/checks/*/check.json")):
        cap = json.loads(record.read_text(encoding="utf-8"))
        if cap.get("rule_id") and cap.get("weakness_id"):
            out[str(cap["rule_id"])] = str(cap["weakness_id"])
    return out


def shipped(root: Path | None = None) -> tuple[Adapter, ...]:
    """The adapters the tree ships, each handed its tool's check map and the catalogue's rule-to-weakness map."""
    adapters: tuple[Adapter, ...] = (
        AstGrepAdapter(),
        GitleaksAdapter(),
        InternalChecksAdapter(),
        OsvAdapter(),
        SemgrepAdapter(),
        TrivyAdapter(check_ids=_map("trivy", "check_ids", root)),
    )
    weaknesses = _weaknesses(root)
    for adapter in adapters:
        adapter.weaknesses = weaknesses
    return adapters


#: The adapters the tree ships, by tool id. A tool with no entry here has no converter and cannot produce a finding.
SHIPPED: tuple[Adapter, ...] = shipped()
ADAPTERS: dict[str, Adapter] = {adapter.tool_id: adapter for adapter in SHIPPED}

__all__ = ["ADAPTERS", "SHIPPED", "Adapter", "AdapterRefused", "AdapterResult", "AstGrepAdapter", "Discarded",
           "GitleaksAdapter", "InternalChecksAdapter", "OsvAdapter", "RunContext", "SemgrepAdapter", "TrivyAdapter",
           "Unmapped", "shipped"]
