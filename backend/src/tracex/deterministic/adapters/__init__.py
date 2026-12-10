"""Adapters: the only code that reads a tool's own output, one module per tool at one pinned version."""

from __future__ import annotations

from tracex.deterministic.adapters.ast_grep import AstGrepAdapter
from tracex.deterministic.adapters.base import Adapter, AdapterRefused, AdapterResult, Discarded, RunContext, Unmapped
from tracex.deterministic.adapters.gitleaks import GitleaksAdapter
from tracex.deterministic.adapters.osv import OsvAdapter
from tracex.deterministic.adapters.semgrep import SemgrepAdapter
from tracex.deterministic.adapters.trivy import TrivyAdapter

#: The adapters the tree ships, by tool id. A tool with no entry here has no converter and cannot produce a finding.
SHIPPED: tuple[Adapter, ...] = (AstGrepAdapter(), GitleaksAdapter(), OsvAdapter(), SemgrepAdapter(), TrivyAdapter())
ADAPTERS: dict[str, Adapter] = {adapter.tool_id: adapter for adapter in SHIPPED}

__all__ = ["ADAPTERS", "SHIPPED", "Adapter", "AdapterRefused", "AdapterResult", "AstGrepAdapter", "Discarded", "GitleaksAdapter",
           "OsvAdapter", "RunContext", "SemgrepAdapter", "TrivyAdapter", "Unmapped"]
