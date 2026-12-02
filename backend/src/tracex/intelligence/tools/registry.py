"""Registry of approved tools, capabilities, rules and weaknesses with dangling-reference detection.

TRX-25 / TEST-005: a dangling capability, weakness or rule reference must fail validation (and CI).
Uploaded content can never add registry entries: the registry is read from the repository only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tracex.core.limits import repo_root


@dataclass
class Registry:
    weaknesses: dict[str, dict[str, Any]] = field(default_factory=dict)
    capabilities: dict[str, dict[str, Any]] = field(default_factory=dict)
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)  # rule id -> {pack, metadata}
    errors: list[str] = field(default_factory=list)


def _json_dir(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.is_dir():
        for f in sorted(path.glob("*.json")):
            doc = json.loads(f.read_text(encoding="utf-8"))
            out[doc["id"]] = doc
    return out


def load_registry(root: Path | None = None) -> Registry:
    root = root or repo_root()
    reg = Registry(
        weaknesses=_json_dir(root / "knowledge" / "weaknesses"),
        capabilities=_json_dir(root / "capabilities"),
        tools=_json_dir(root / "tool-definitions"),
    )
    for pack in sorted((root / "rules").glob("*")):
        if not pack.is_dir():
            continue
        for f in sorted(pack.glob("*.yml")):
            for rule in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("rules", []):
                reg.rules[rule["id"]] = {"pack": pack.name, "metadata": rule.get("metadata", {}), "file": str(f.relative_to(root))}
    for tool in reg.tools.values():  # rules built into a reviewed tool (no rule file), e.g. advisory matching
        for rid, wid in tool.get("builtin_rules", {}).items():
            reg.rules[rid] = {"pack": f"builtin:{tool['id']}", "metadata": {"weakness_id": wid},
                              "file": f"tool-definitions/{tool['id']}.json"}
    validate(reg, root)
    return reg


def validate(reg: Registry, root: Path) -> None:
    for wk in reg.weaknesses.values():
        for cap in wk.get("capability_refs", []):
            if cap not in reg.capabilities:
                reg.errors.append(f"{wk['id']}: dangling capability reference {cap}")
        for rule in wk.get("rule_refs", []):
            if rule not in reg.rules:
                reg.errors.append(f"{wk['id']}: dangling rule reference {rule}")
    for cap in reg.capabilities.values():
        if cap["weakness_id"] not in reg.weaknesses:
            reg.errors.append(f"{cap['id']}: dangling weakness reference {cap['weakness_id']}")
        if cap["tool_id"] not in reg.tools:
            reg.errors.append(f"{cap['id']}: dangling tool reference {cap['tool_id']}")
        if cap["rule_id"] not in reg.rules:
            reg.errors.append(f"{cap['id']}: dangling rule reference {cap['rule_id']}")
        for kind, rel in cap.get("fixtures", {}).items():
            if not (root / rel).is_dir():
                reg.errors.append(f"{cap['id']}: missing {kind} fixture {rel}")
    for rid, rule in reg.rules.items():
        wid = rule["metadata"].get("weakness_id")
        if wid not in reg.weaknesses:
            reg.errors.append(f"rule {rid}: dangling weakness reference {wid}")
        if not any(c["rule_id"] == rid for c in reg.capabilities.values()):
            reg.errors.append(f"rule {rid}: not referenced by any capability")
    for tool in reg.tools.values():
        if tool.get("profile") != "static-offline":
            reg.errors.append(f"tool {tool['id']}: unsupported profile {tool.get('profile')}")


class RegistryError(Exception):
    pass


def require_valid(reg: Registry) -> Registry:
    if reg.errors:
        raise RegistryError("; ".join(reg.errors))
    return reg
