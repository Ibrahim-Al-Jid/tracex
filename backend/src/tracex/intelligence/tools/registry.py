"""Registry of approved tools, capabilities, rules and weaknesses with dangling-reference detection.

TRX-25 / TEST-005: a dangling capability, weakness or rule reference must fail validation (and CI).
Uploaded content can never add registry entries: the registry is read from the repository only.
"""

from __future__ import annotations

import hashlib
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
    packs: dict[str, dict[str, Any]] = field(default_factory=dict)  # pack name -> manifest.json
    errors: list[str] = field(default_factory=list)


def _json_dir(path: Path, errors: list[str] | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.is_dir():
        for f in sorted(path.glob("*.json")):
            doc = json.loads(f.read_text(encoding="utf-8"))
            if errors is not None and doc["id"] in out:
                errors.append(f"{f.name}: duplicate id {doc['id']}")
            out[doc["id"]] = doc
    return out


def load_registry(root: Path | None = None) -> Registry:
    root = root or repo_root()
    reg = Registry()
    reg.weaknesses = _json_dir(root / "knowledge" / "weaknesses", reg.errors)
    reg.capabilities = _json_dir(root / "capabilities", reg.errors)
    reg.tools = _json_dir(root / "tool-definitions", reg.errors)
    for pack in sorted((root / "rules").glob("*")):
        if not pack.is_dir():
            continue
        if (pack / "manifest.json").is_file():
            reg.packs[pack.name] = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
        for f in sorted(pack.glob("*.yml")):
            for rule in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("rules", []):
                if rule["id"] in reg.rules:
                    reg.errors.append(f"rule {rule['id']}: defined twice ({reg.rules[rule['id']]['file']} and {f.name})")
                reg.rules[rule["id"]] = {"pack": pack.name, "metadata": rule.get("metadata", {}), "file": str(f.relative_to(root))}
    for tool in reg.tools.values():  # rules built into a reviewed tool (no rule file), e.g. advisory matching
        for rid, wid in tool.get("builtin_rules", {}).items():
            # A builtin rule has no rule file of its own: the tool definition is its declaration, so its pack is the
            # tool's pack, its version is the tool version, and its CWE is the one the weakness record owns.
            reg.rules[rid] = {"pack": tool.get("rule_pack", f"builtin:{tool['id']}"), "builtin": True,
                              "metadata": {"weakness_id": wid, "rule_pack": tool.get("rule_pack"),
                                           "rule_version": tool.get("version"),
                                           "cwe": list(reg.weaknesses.get(wid, {}).get("cwe", []))},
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
    validate_catalog(reg, root)


class RegistryError(Exception):
    pass


def require_valid(reg: Registry) -> Registry:
    if reg.errors:
        raise RegistryError("; ".join(reg.errors))
    return reg


# --- R1.2: manifests, catalogue consistency and digests -------------------------------------------------------

SUPPORT_STATES = ("planned", "experimental", "implemented", "tested", "benchmarked", "supported", "unsupported")
CAPABILITY_FIELDS = ("id", "version", "weakness_id", "languages", "tool_id", "tool_version", "rule_pack", "rule_id",
                     "applicability", "support_state", "evidence_requirements", "fixtures")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_catalog(reg: Registry, root: Path) -> None:
    """Pack manifests (file digests and rule lists), capability shape, and cross-references that the older checks miss."""
    for pack in sorted(p for p in (root / "rules").glob("*") if p.is_dir()):
        man = reg.packs.get(pack.name)
        if man is None:
            reg.errors.append(f"pack {pack.name}: manifest.json is missing")
            continue
        if man.get("pack") != pack.name:
            reg.errors.append(f"pack {pack.name}: manifest names pack {man.get('pack')}")
        if man.get("tool_id") not in reg.tools:
            reg.errors.append(f"pack {pack.name}: dangling tool reference {man.get('tool_id')}")
        listed = man.get("files", {})
        on_disk = sorted(f.name for f in pack.glob("*.yml"))
        for name in sorted(set(on_disk) - set(listed)):
            reg.errors.append(f"pack {pack.name}: rule file {name} is not listed in the manifest")
        for name, digest in sorted(listed.items()):
            if name not in on_disk:
                reg.errors.append(f"pack {pack.name}: manifest lists missing file {name}")
            elif file_sha256(pack / name) != digest:
                reg.errors.append(f"pack {pack.name}: {name} changed since the manifest was generated (digest mismatch)")
        in_pack = sorted(rid for rid, r in reg.rules.items() if r["pack"] == pack.name)
        if sorted(man.get("rules", [])) != in_pack:
            reg.errors.append(f"pack {pack.name}: manifest rule list differs from the rules in the pack")
    for rid, rule in reg.rules.items():
        meta = rule["metadata"]
        for key in ("weakness_id", "cwe", "rule_pack", "rule_version"):
            if not meta.get(key):
                reg.errors.append(f"rule {rid}: metadata.{key} is missing")
        if meta.get("rule_pack") not in (None, rule["pack"]):
            reg.errors.append(f"rule {rid}: metadata.rule_pack {meta.get('rule_pack')} is not its directory {rule['pack']}")
        wk = reg.weaknesses.get(meta.get("weakness_id", ""))
        if wk is not None:
            if rid not in wk.get("rule_refs", []):
                reg.errors.append(f"rule {rid}: {wk['id']} does not list it in rule_refs")
            if sorted(meta.get("cwe", [])) != sorted(wk.get("cwe", [])):
                reg.errors.append(f"rule {rid}: CWE list differs from {wk['id']}")
    for cap in reg.capabilities.values():
        for key in CAPABILITY_FIELDS:
            if key not in cap:
                reg.errors.append(f"{cap['id']}: missing field {key}")
        if cap.get("support_state") not in SUPPORT_STATES:
            reg.errors.append(f"{cap['id']}: unknown support_state {cap.get('support_state')}")
        ctool = reg.tools.get(cap.get("tool_id", ""))
        if ctool is not None and cap.get("tool_version") != ctool.get("version"):
            reg.errors.append(
                f"{cap['id']}: pinned tool_version {cap.get('tool_version')} differs from {ctool['id']} {ctool.get('version')}")
        crule = reg.rules.get(cap.get("rule_id", ""))
        if crule is not None and cap.get("rule_pack") != crule["pack"]:
            reg.errors.append(f"{cap['id']}: rule_pack {cap.get('rule_pack')} but rule lives in {rule['pack']}")
        if crule is not None and crule["metadata"].get("weakness_id") != cap.get("weakness_id"):
            reg.errors.append(f"{cap['id']}: rule maps to {rule['metadata'].get('weakness_id')}, capability to {cap.get('weakness_id')}")
        owner = reg.weaknesses.get(cap.get("weakness_id", ""))
        if owner is not None and cap["id"] not in owner.get("capability_refs", []):
            reg.errors.append(f"{cap['id']}: {owner['id']} does not list it in capability_refs")
        for kind in ("positive", "clean"):
            if kind not in cap.get("fixtures", {}):
                reg.errors.append(f"{cap['id']}: no {kind} fixture declared")
            else:
                d = root / cap["fixtures"][kind]
                if d.is_dir() and not any(p.is_file() for p in d.rglob("*")):
                    reg.errors.append(f"{cap['id']}: {kind} fixture is empty")


def pack_digest(reg: Registry, pack: str) -> str:
    """Digest of one rule pack: its manifest (rule files by digest, rule ids, tool) plus the pinned tool version."""
    man = reg.packs[pack]
    tool = reg.tools[man["tool_id"]]
    doc = {"pack": man, "tool": {"id": tool["id"], "version": tool.get("version"), "argv": tool.get("argv")}}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capability_digest(reg: Registry, capability_id: str) -> str:
    """Identity of a check as it ran: the capability record, its tool and exact tool version, its rule (by pack
    digest) and the weakness definition version. A change in any of them changes the digest, so a comparison
    across runs can tell whether the check itself changed (Blueprint 05, 'Evidence and comparison procedure')."""
    cap = reg.capabilities[capability_id]
    tool = reg.tools[cap["tool_id"]]
    wk = reg.weaknesses[cap["weakness_id"]]
    doc = {"capability": cap, "tool_id": tool["id"], "tool_version": tool.get("version"),
           "pack_digest": pack_digest(reg, cap["rule_pack"]), "weakness_source_version": wk.get("source_version")}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
