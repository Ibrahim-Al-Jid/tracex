"""Registry of approved tools, capabilities, rules and weaknesses with dangling-reference detection.

TRX-25 / TEST-005: a dangling capability, weakness or rule reference must fail validation (and CI).
Uploaded content can never add registry entries: the registry is read from the repository only.

The detection knowledge lives in ``engine/``: the weakness records in ``engine/weaknesses/``, the tool definitions in
``engine/tools/``, the advisory data in ``engine/advisories/`` and one folder per check in ``engine/checks/`` holding
that check's record (``check.json``), its rules and its fixtures. A tree that still carries the older layout
(``capabilities/``, ``rules/``, ``knowledge/weaknesses``, ``tool-definitions/``) is read the same way, so the move can
land one folder at a time and a test can prove that both layouts produce the same registry.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tracex.core.limits import repo_root

ENGINE_DIR = "engine"
CHECK_RECORD = "check.json"
# A tool's rule files are YAML, and a tool whose behaviour a config file changes keeps that file in the same folder:
# gitleaks reads TOML. Both are digested, because a config change has to change the digest the cache keys on, while
# only the YAML files define rules.
RULE_SUFFIXES = (".yml", ".yaml")
CONFIG_SUFFIXES = (".toml",)
# A config file can also be a dotfile with no suffix at all: trivy reads .trivyignore, and a dotfile that changes
# what a scanner reports is as much a part of the record as a TOML file is. Listed by name, because there is no
# suffix to match on.
CONFIG_NAMES = (".trivyignore",)
DIGESTED_SUFFIXES = RULE_SUFFIXES + CONFIG_SUFFIXES

#: The kinds of fixture a check record may declare. A kind is how the fixture is used, not a free label, and each one
#: is named here with its meaning so a reader does not have to open a test to learn why it exists:
#:   positive     - a tree the check must report on.
#:   clean        - a tree the check must stay quiet on.
#:   no_lockfile  - a dependency check with nothing to read, so it must skip rather than guess.
#:   partial      - a tree that must produce some findings and not others.
#:   unmapped     - a tree whose scan reports checks no capability ships. The scan reads them - they are normalised
#:                  before the registry boundary sees them - and they are kept out of the published findings there; the
#:                  report carries one limitations line naming how many and which checks, and the run is marked partial.
FIXTURE_KINDS = ("positive", "clean", "no_lockfile", "partial", "unmapped")

#: Every placeholder a tool definition's argv may contain. Closed on purpose: a placeholder is a promise that a value
#: will be supplied at run time, so one the runner does not know is an error when the definition is read, not a literal
#: that reaches the tool. ``{config}`` is the path of the config file the covered checks declare (see the dispatcher).
TOOL_ARGV_PLACEHOLDERS = ("{targets}", "{lockfiles}", "{runtime_python}", "{tool_root}", "{config}")
PLACEHOLDER_RE = re.compile(r"\{[a-z_]+\}")


def _digested_files(folder: Path) -> list[Path]:
    """Every file in a pack or check folder whose content can change what the tool reports."""
    return sorted(p for p in folder.glob("*")
                  if p.is_file() and (p.suffix in DIGESTED_SUFFIXES or p.name in CONFIG_NAMES))


@dataclass
class Registry:
    weaknesses: dict[str, dict[str, Any]] = field(default_factory=dict)
    capabilities: dict[str, dict[str, Any]] = field(default_factory=dict)
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)  # rule id -> {pack|check, metadata, file}
    packs: dict[str, dict[str, Any]] = field(default_factory=dict)  # pack name -> manifest.json (older layout only)
    errors: list[str] = field(default_factory=list)


def engine_root(root: Path) -> Path:
    """The one folder the detection knowledge lives in."""
    return root / ENGINE_DIR


def _layout_dir(root: Path, engine_sub: str, legacy: str) -> Path:
    """The engine folder when the tree has one, otherwise the path it replaces.

    Read per folder rather than once for the whole tree, so a tree half-way through the move (weaknesses moved, checks
    not yet) still resolves every part of the registry.
    """
    engine = engine_root(root) / engine_sub
    return engine if engine.is_dir() else root / legacy


def record_path(root: Path, check_id: str) -> Path:
    """Where a check's record lives: its own folder once it has moved, otherwise the older capabilities folder."""
    folder = engine_root(root) / "checks" / check_id / CHECK_RECORD
    return folder if folder.is_file() else root / "capabilities" / f"{check_id}.json"


def _json_dir(path: Path, errors: list[str] | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.is_dir():
        for f in sorted(path.glob("*.json")):
            doc = json.loads(f.read_text(encoding="utf-8"))
            if errors is not None and doc["id"] in out:
                errors.append(f"{f.name}: duplicate id {doc['id']}")
            out[doc["id"]] = doc
    return out


def _load_rules(reg: Registry, path: Path, root: Path, **where: str) -> None:
    """Every rule a file defines, keyed by rule id. ``where`` is the pack or the check the file belongs to."""
    for rule in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules", []):
        if rule["id"] in reg.rules:
            reg.errors.append(f"rule {rule['id']}: defined twice ({reg.rules[rule['id']]['file']} and {path.name})")
        reg.rules[rule["id"]] = {**where, "metadata": rule.get("metadata", {}),
                                 "file": str(path.relative_to(root))}


def _load_rule_packs(reg: Registry, root: Path) -> None:
    """The older layout: one folder per rule pack, its rules beside its manifest, its fixtures inside it."""
    for pack in sorted((root / "rules").glob("*")):
        if not pack.is_dir():
            continue
        if (pack / "manifest.json").is_file():
            reg.packs[pack.name] = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
        for f in _digested_files(pack):
            if f.suffix in RULE_SUFFIXES:  # a config file is digested, not parsed for rules
                _load_rules(reg, f, root, pack=pack.name)


def _load_check_folders(reg: Registry, checks: Path, root: Path) -> None:
    """One folder per check: its record, its rules and its fixtures, in one place.

    The folder name is the check id, so the record and its folder cannot disagree. Fixture paths in the record are
    relative to the folder and are resolved to repository-relative paths here, so every caller that already joins a
    fixture path onto the repository root keeps working.
    """
    for folder in sorted(p for p in checks.iterdir() if p.is_dir()):
        record = folder / CHECK_RECORD
        if not record.is_file():
            reg.errors.append(f"check folder {folder.name}: {CHECK_RECORD} is missing")
            continue
        doc = json.loads(record.read_text(encoding="utf-8"))
        if doc.get("id") != folder.name:
            reg.errors.append(f"check folder {folder.name}: record names check {doc.get('id')}")
        if doc.get("id") in reg.capabilities:
            reg.errors.append(f"check folder {folder.name}: duplicate id {doc.get('id')}")
        doc["fixtures"] = {kind: (folder / rel).relative_to(root).as_posix()
                           for kind, rel in doc.get("fixtures", {}).items()}
        reg.capabilities[doc["id"]] = doc
        for f in _digested_files(folder / "rules"):
            if f.suffix in RULE_SUFFIXES:
                _load_rules(reg, f, root, check=folder.name)


def load_registry(root: Path | None = None) -> Registry:
    root = root or repo_root()
    reg = Registry()
    reg.weaknesses = _json_dir(_layout_dir(root, "weaknesses", "knowledge/weaknesses"), reg.errors)
    tools_dir = _layout_dir(root, "tools", "tool-definitions")
    reg.tools = _json_dir(tools_dir, reg.errors)
    checks = engine_root(root) / "checks"
    if checks.is_dir():
        _load_check_folders(reg, checks, root)
    # A check that has not moved yet is still in the older folders, so both are read while the move is in flight.
    for cid, doc in _json_dir(root / "capabilities", reg.errors).items():
        if cid in reg.capabilities:
            reg.errors.append(f"capability {cid}: defined twice (engine/checks and capabilities/)")
        reg.capabilities[cid] = doc
    _load_rule_packs(reg, root)
    for tool in reg.tools.values():  # rules built into a reviewed tool (no rule file), e.g. advisory matching
        for rid, wid in tool.get("builtin_rules", {}).items():
            # A builtin rule has no rule file of its own: the tool definition is its declaration, so its pack is the
            # tool's pack, its version is the tool version, and its CWE is the one the weakness record owns.
            reg.rules[rid] = {"pack": tool.get("rule_pack", f"builtin:{tool['id']}"), "builtin": True,
                              "metadata": {"weakness_id": wid, "rule_pack": tool.get("rule_pack"),
                                           "rule_version": tool.get("version"),
                                           "cwe": list(reg.weaknesses.get(wid, {}).get("cwe", []))},
                              "file": str(tools_dir.relative_to(root) / f"{tool['id']}.json")}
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
        argv_text = " ".join(a for a in tool.get("argv", []) if isinstance(a, str))
        for placeholder in sorted(set(PLACEHOLDER_RE.findall(argv_text))):
            if placeholder not in TOOL_ARGV_PLACEHOLDERS:
                reg.errors.append(f"tool {tool['id']}: argv placeholder {placeholder} is not one the runner supplies")
        config_file = tool.get("config_file")
        if "{config}" in argv_text:
            if not isinstance(config_file, str) or not config_file or "/" in config_file or config_file in (".", ".."):
                reg.errors.append(f"tool {tool['id']}: argv uses {{config}} but config_file is not a plain file name")
        elif config_file:
            reg.errors.append(f"tool {tool['id']}: config_file {config_file} is declared but argv never uses {{config}}")
    validate_catalog(reg, root)


class RegistryError(Exception):
    pass


def require_valid(reg: Registry) -> Registry:
    if reg.errors:
        raise RegistryError("; ".join(reg.errors))
    return reg


# --- R1.2: manifests, catalogue consistency and digests -------------------------------------------------------

SUPPORT_STATES = ("planned", "implemented", "integrated", "functionally_verified", "supported", "unsupported")
CAPABILITY_FIELDS = ("id", "version", "weakness_id", "languages", "tool_id", "tool_version", "rule_id",
                     "applicability", "support_state", "evidence_requirements", "fixtures")

#: The language list of a check that reads every file: a secrets or misconfiguration scanner. It is a sentinel, not a
#: language name, so it is declared here - where a capability record's shape is defined - and resolved in exactly one
#: place (``applicability.file_matches``). A vocabulary of real language names lands with ``engine/languages.json``
#: (#248), and the token has to appear there as a named entry with its meaning (#272); until then the checks below are
#: what keep it from being a free string that happens to match everything: it cannot be empty, it cannot be mixed with
#: names, and it cannot be anything but a string.
ANY_LANGUAGE = "any"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest_value(digest: str) -> str:
    """The hash a record carries, which is written ``sha256:<hex>`` so a secret scanner does not read it as a key.

    The label is not cosmetic and an allowlist is not the fix. The detector fired on the word "credentials" in one rule
    file's name, not on the hex: a bare hex under a name with no key-like word does not trip it. The label closes the
    finding for any future file name containing key, token, secret, credential, auth, client, password or api, which is
    why it is kept on both sides of the comparison rather than exempting a path.
    """
    return digest.split(":", 1)[1] if digest.startswith("sha256:") else digest


def _validate_rule_packs(reg: Registry, root: Path) -> None:
    """Pack manifests (file digests and rule lists) of the older layout: the same guarantee a check folder gives."""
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
        on_disk = [f.name for f in _digested_files(pack)]
        for name in sorted(set(on_disk) - set(listed)):
            reg.errors.append(f"pack {pack.name}: rule file {name} is not listed in the manifest")
        for name, digest in sorted(listed.items()):
            if name not in on_disk:
                reg.errors.append(f"pack {pack.name}: manifest lists missing file {name}")
            elif file_sha256(pack / name) != digest_value(digest):
                reg.errors.append(f"pack {pack.name}: {name} changed since the manifest was generated (digest mismatch)")
        in_pack = sorted(rid for rid, r in reg.rules.items() if r.get("pack") == pack.name)
        if sorted(man.get("rules", [])) != in_pack:
            reg.errors.append(f"pack {pack.name}: manifest rule list differs from the rules in the pack")


def _validate_check_folder_files(reg: Registry, folder: Path, cap: dict[str, Any]) -> None:
    """Every file in a check's rules directory is digested, or it is an error.

    A file the digest does not cover is a file that can change what the tool reports without changing the record or the
    cache key: the scan would be replayed from a cache entry the change never invalidated. A dotfile is the easy way to
    be invisible here (``.trivyignore`` was), so the rule is by presence, not by suffix.
    """
    rules_dir = folder / "rules"
    if not rules_dir.is_dir():
        return
    for path in sorted(p for p in rules_dir.rglob("*") if p.is_file()):
        if path.name in CONFIG_NAMES or path.suffix in DIGESTED_SUFFIXES:
            continue
        rel = path.relative_to(folder).as_posix()
        reg.errors.append(f"{cap['id']}: {rel} is in the rules directory and is not digested")


def _validate_check_folder_fixtures(reg: Registry, root: Path, folder: Path, cap: dict[str, Any]) -> None:
    """A check's fixtures: known kinds, inside its own folder, and every fixture directory listed.

    The record is the whole declaration. A fixture the record does not name is a tree nobody proved the check against,
    and a path that climbs out of the folder is a check reading another check's fixtures - or, worse, a path outside
    the engine tree that happens to exist.
    """
    declared: dict[str, str] = {}
    folder_abs = folder.resolve()
    # The loader has already rewritten a check folder's fixture paths to repository-relative ones, so a declared path
    # arrives in either shape. Both resolve against the folder itself, which is the only place a fixture may live.
    for kind, rel in sorted(cap.get("fixtures", {}).items()):
        if kind not in FIXTURE_KINDS:
            reg.errors.append(f"{cap['id']}: unknown fixture kind {kind} (known: {', '.join(FIXTURE_KINDS)})")
            continue
        # A repository-relative path is already written from the tree root; anything else is relative to the folder.
        resolved = (root / rel).resolve() if str(rel).startswith(f"{ENGINE_DIR}/") else (folder / rel).resolve()
        inside = resolved if resolved == folder_abs or folder_abs in resolved.parents else None
        if inside is None:
            reg.errors.append(f"{cap['id']}: {kind} fixture {rel} is outside the check folder")
            continue
        declared[kind] = inside.relative_to(folder_abs).as_posix()
    fixtures_dir = folder / "fixtures"
    if fixtures_dir.is_dir():
        for entry in sorted(p for p in fixtures_dir.iterdir()):
            # Written from the folder, once: "fixtures/partial", the path a reader can go and look at. The declared
            # values are in the same shape, so this compares like with like whatever the root was given as.
            rel = f"fixtures/{entry.name}"
            if rel not in declared.values():
                reg.errors.append(f"{cap['id']}: {rel} is not declared in check.json")


def _validate_check_folder(reg: Registry, root: Path, cap: dict[str, Any]) -> None:
    """A check folder is its own manifest: the rules it lists are the rules it holds, by digest, and nothing else."""
    folder = engine_root(root) / "checks" / cap["id"]
    listed = cap.get("rules", {})
    on_disk = [f.name for f in _digested_files(folder / "rules")]
    for name in sorted(set(on_disk) - set(listed)):
        reg.errors.append(f"{cap['id']}: rule file {name} is not listed in check.json")
    for name, digest in sorted(listed.items()):
        if name not in on_disk:
            reg.errors.append(f"{cap['id']}: check.json lists missing rule file {name}")
        elif file_sha256(folder / "rules" / name) != digest_value(digest):
            reg.errors.append(f"{cap['id']}: {name} changed since check.json was written (digest mismatch)")
    for rid, rule in reg.rules.items():
        if rule.get("check") != cap["id"]:
            continue
        if not rule["file"].startswith(f"{ENGINE_DIR}/checks/{cap['id']}/rules/"):
            reg.errors.append(f"{cap['id']}: rule {rid} is not in its own folder ({rule['file']})")
        if rule["metadata"].get("weakness_id") != cap.get("weakness_id"):
            reg.errors.append(f"{cap['id']}: rule {rid} maps to {rule['metadata'].get('weakness_id')}")
    _validate_check_folder_files(reg, folder, cap)
    _validate_check_folder_fixtures(reg, root, folder, cap)
    # A rule built into a reviewed tool has no rule file: the tool definition declares it, so the folder holds none.
    rule_id = cap.get("rule_id")
    builtin = bool(reg.rules.get(rule_id or "", {}).get("builtin"))
    if not builtin and rule_id not in {rid for rid, rule in reg.rules.items() if rule.get("check") == cap["id"]}:
        reg.errors.append(f"{cap['id']}: rule_id {rule_id} is not defined by the rules in its folder")


def validate_catalog(reg: Registry, root: Path) -> None:
    """Pack manifests (file digests and rule lists), capability shape, and cross-references that the older checks miss."""
    _validate_rule_packs(reg, root)
    for cid, cap in reg.capabilities.items():
        if (engine_root(root) / "checks" / cid / CHECK_RECORD).is_file():
            _validate_check_folder(reg, root, cap)
    for rid, rule in reg.rules.items():
        meta = rule["metadata"]
        for key in ("weakness_id", "cwe", "rule_pack", "rule_version"):
            if not meta.get(key):
                reg.errors.append(f"rule {rid}: metadata.{key} is missing")
        if rule.get("pack") is not None and meta.get("rule_pack") not in (None, rule["pack"]):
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
        languages = cap.get("languages")
        if (not isinstance(languages, list) or not languages
                or not all(isinstance(name, str) and name for name in languages)):
            reg.errors.append(f"{cap['id']}: languages must be a non-empty list of names")
        elif ANY_LANGUAGE in languages and len(languages) > 1:
            reg.errors.append(
                f"{cap['id']}: languages names {ANY_LANGUAGE} beside {sorted(set(languages) - {ANY_LANGUAGE})}, which "
                f"says nothing a reader can act on: {ANY_LANGUAGE} already means every file")
        if cap.get("support_state") not in SUPPORT_STATES:
            reg.errors.append(f"{cap['id']}: unknown support_state {cap.get('support_state')}")
        ctool = reg.tools.get(cap.get("tool_id", ""))
        if ctool is not None and cap.get("tool_version") != ctool.get("version"):
            reg.errors.append(
                f"{cap['id']}: pinned tool_version {cap.get('tool_version')} differs from {ctool['id']} {ctool.get('version')}")
        crule = reg.rules.get(cap.get("rule_id", ""))
        # A moved check's record has no rule_pack: the folder it sits in is its pack, and _validate_check_folder holds
        # the rule to it. An older record still names its pack, and that has to be the pack the rule is in.
        if (crule is not None and crule.get("pack") is not None and cap.get("rule_pack") is not None
                and cap["rule_pack"] != crule["pack"]):
            reg.errors.append(f"{cap['id']}: rule_pack {cap.get('rule_pack')} but rule lives in {crule['pack']}")
        if crule is not None and crule["metadata"].get("weakness_id") != cap.get("weakness_id"):
            reg.errors.append(f"{cap['id']}: rule maps to {crule['metadata'].get('weakness_id')}, capability to {cap.get('weakness_id')}")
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
    """Digest of one rule pack: its manifest (rule files by digest, rule ids, tool) plus the pinned tool version.

    A tool whose rules are built in and whose checks own their config has no pack folder to read: what it runs with is
    its own definition and the rule ids it declares, so that is what is digested rather than a pack that is not there.
    """
    man = reg.packs.get(pack)
    if man is None:
        tool = next((t for t in reg.tools.values() if t.get("rule_pack") == pack), None)
        if tool is None:
            raise KeyError(pack)
        doc = {"pack": {"pack": pack, "rules": sorted(tool.get("builtin_rules", {}))},
               "tool": {"id": tool["id"], "version": tool.get("version"), "argv": tool.get("argv")}}
        return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    tool = reg.tools[man["tool_id"]]
    doc = {"pack": man, "tool": {"id": tool["id"], "version": tool.get("version"), "argv": tool.get("argv")}}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capability_digest(reg: Registry, capability_id: str, root: Path | None = None) -> str:
    """Identity of a check as it ran: the capability record, its tool and exact tool version, the digest of its rule
    file and the weakness definition version. A change in any of them changes the digest, so a comparison across runs
    can tell whether the check itself changed (Blueprint 05, 'Evidence and comparison procedure').

    The rules are digested by their own files, not by the pack they used to sit in: a check owns its rules now, and a
    moved check's record already lists them by digest, validated when the registry loads, so the digest needs no disk.
    """
    root = root or repo_root()
    cap = reg.capabilities[capability_id]
    tool = reg.tools[cap["tool_id"]]
    wk = reg.weaknesses[cap["weakness_id"]]
    rule = reg.rules.get(cap.get("rule_id") or "")
    if cap.get("rules"):
        rule_digests = dict(cap["rules"])  # a moved check: its record lists its rule files by digest
    elif rule is None or rule.get("builtin"):
        rule_digests = {}
    else:  # a check still in the older layout: the one rule file its record names
        rule_digests = {Path(rule["file"]).name: file_sha256(root / rule["file"])}
    doc = {"capability": cap, "tool_id": tool["id"], "tool_version": tool.get("version"),
           "rule_digests": rule_digests, "weakness_source_version": wk.get("source_version")}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
