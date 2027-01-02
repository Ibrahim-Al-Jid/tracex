"""Registry of approved tools, capabilities, rules and weaknesses with dangling-reference detection.

TRX-25 / TEST-005: a dangling capability, weakness or rule reference must fail validation (and CI).
Uploaded content can never add registry entries: the registry is read from the repository only.

The detection knowledge lives in ``catalog/``: the weakness records in ``catalog/weaknesses/``, the tool definitions in
``catalog/tools/``, the advisory data in ``catalog/advisories/`` and one folder per check in ``catalog/checks/`` holding
that check's record (``check.json``), its rules and its fixtures. There is one layout: the folders the move left behind
(``capabilities/``, ``rules/``, ``knowledge/weaknesses``, ``tool-definitions/``) are no longer in the tree, and a tree that
carries one of them is not read through a fallback. A check the engine does not hold is not a check.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tracex.core.limits import repo_root
from tracex.deterministic.layout import (  # noqa: F401  (re-exported: callers and tests read these from the catalogue)
    CONFIG_NAMES,
    CONFIG_SUFFIXES,
    DIGESTED_SUFFIXES,
    ENGINE_DIR,
    RULE_SUFFIXES,
    engine_root,
)
from tracex.deterministic.licence import read_register
from tracex.deterministic.taxonomy import CWE_FILE, TaxonomyUnavailable, taxonomies
from tracex.deterministic.vocabulary import LANGUAGES_FILE, LanguagesUnavailable, languages

CHECK_RECORD = "check.json"

#: The kinds of fixture a check record may declare. A kind is how the fixture is used, not a free label, and each one
#: is named here with its meaning so a reader does not have to open a test to learn why it exists:
#:   positive     - a tree the check must report on.
#:   clean        - a tree the check must stay quiet on.
#:   no_lockfile  - a dependency check with nothing to read, so it must skip rather than guess.
#:   partial      - a tree that must produce some findings and not others.
#:   unmapped     - a tree whose scan reports checks no capability ships. The scan reads them - they are normalised
#:                  before the registry boundary sees them - and they are kept out of the published findings there; the
#:                  report carries one limitations line naming how many and which checks, and the run is marked partial.
#:   fixed        - the positive tree with the problem corrected. The check must stay quiet on it: a check that fires
#:                  on the fix reports the repair as the defect.
#:   near_miss    - a tree that looks like the problem and is not. The check must stay quiet on it: a check that fires
#:                  here reports a defect nobody has.
FIXTURE_KINDS = ("positive", "clean", "no_lockfile", "partial", "unmapped", "fixed", "near_miss")

#: The four trees a record above ``implemented`` owes, and the states that owe them (detection catalogue, step 0.6).
BAR_FIXTURE_KINDS = ("positive", "clean", "fixed", "near_miss")

#: How a tool answers "what did you read?", which is the question the promotion bar asks every tree.
#:
#: `files` - the tool counts the files it opened, so a tree it reviewed reports a reviewed count above zero and a tree it
#: could not read reports zero. `findings` - the tool reports what it found and never says how much it read: trivy's
#: misconfiguration scanner and gitleaks both answer with findings or with an empty list, and a reviewed count of zero is
#: their normal answer on a tree that is clean. Asking a `findings` tool for a reviewed count asked it for something it
#: does not produce, and the bar read that silence as a failed scan: seven capabilities were held for it. The bar asks
#: each kind of tool for the evidence that kind of tool can give - a `files` tool for the count, a `findings` tool for a
#: finding on the positive tree and none on the three quiet ones - and never for the other.
TOOL_EVIDENCE = ("files", "findings")
PROVEN_STATES = ("integrated", "functionally_verified", "supported")
#: The shared clean trees, one per format. A capability points its clean fixture at one of these instead of
#: carrying a copy, so the tree a format is proved clean against is the same tree for every check of that format.
SHARED_CLEAN_DIR = f"{ENGINE_DIR}/fixtures/clean"

#: Every placeholder a tool definition's argv may contain. Closed on purpose: a placeholder is a promise that a value
#: will be supplied at run time, so one the runner does not know is an error when the definition is read, not a literal
#: that reaches the tool. ``{config}`` is the path of the config file the covered checks declare (see execution).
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
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)  # rule id -> {check|pack, metadata, file}
    errors: list[str] = field(default_factory=list)


def record_path(root: Path, check_id: str) -> Path:
    """Where a check's record lives: its own folder in the engine."""
    return engine_root(root) / "checks" / check_id / CHECK_RECORD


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
                                 "file": path.relative_to(root).as_posix()}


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
        # A path written from the repository root (the shared clean tree) is already in the shape callers join onto the
        # root; everything else is written from the folder and is resolved here.
        doc["fixtures"] = {kind: (str(rel) if str(rel).startswith(f"{ENGINE_DIR}/") else
                                  (folder / rel).relative_to(root).as_posix())
                           for kind, rel in doc.get("fixtures", {}).items()}
        reg.capabilities[doc["id"]] = doc
        for f in _digested_files(folder / "rules"):
            if f.suffix in RULE_SUFFIXES:
                _load_rules(reg, f, root, check=folder.name)


def derived_ro_binds(root: Path, entry: str, errors: list[str]) -> list[list[str]]:
    """The files a tool's entry module imports from its own folder, as the binds the sandbox needs.

    A reviewed tool's code is its own: the entry module and every module it imports from the same folder have to be
    readable inside the sandbox, and listing them by hand made every new predicate module a config edit waiting to be
    forgotten. A missing bind is not a wrong finding: the tool dies at import and the whole run is reported as a tool
    failure, which is what happened when the first per-concept predicate landed. The list is computed from the imports
    themselves, so a module the entry module imports is bound without being named anywhere, and it is sorted so the same
    tree always produces the same binds.
    """
    entry_path = root / entry
    if not entry_path.is_file():
        errors.append(f"derive_ro_binds names a file that is not there: {entry}")
        return []
    folder = entry_path.parent
    seen: set[str] = set()
    pending = [entry_path]
    while pending:
        path = pending.pop()
        rel = path.relative_to(root).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            errors.append(f"{rel}: cannot be parsed while deriving its binds")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                candidate = folder / (name.split(".")[0] + ".py")
                if candidate.is_file():
                    pending.append(candidate)
    return [[rel, "/work/checks/" + Path(rel).name] for rel in sorted(seen)]


def load_registry(root: Path | None = None) -> Registry:
    root = root or repo_root()
    reg = Registry()
    reg.weaknesses = _json_dir(engine_root(root) / "weaknesses", reg.errors)
    tools_dir = engine_root(root) / "tools"
    reg.tools = _json_dir(tools_dir, reg.errors)
    for tool in reg.tools.values():
        # A tool that names its entry module has its binds derived from that module's imports, so the tool record never
        # lists the files its own code is made of.
        if tool.get("derive_ro_binds"):
            tool["extra_ro_binds"] = derived_ro_binds(root, str(tool["derive_ro_binds"]), reg.errors)
    checks = engine_root(root) / "checks"
    if checks.is_dir():
        _load_check_folders(reg, checks, root)
    for tool in reg.tools.values():  # rules built into a reviewed tool (no rule file), e.g. advisory matching
        for rid, wid in tool.get("builtin_rules", {}).items():
            # A builtin rule has no rule file of its own: the tool definition is its declaration, so it belongs to no
            # folder of rules, its version is the tool version, and its CWE is the one the weakness record owns. A tool
            # no longer names a rule pack: the checks that run it own their rules, and the folder it used to name is gone.
            builtin_pack = f"builtin:{tool['id']}"
            reg.rules[rid] = {"pack": builtin_pack, "builtin": True,
                              "metadata": {"weakness_id": wid, "rule_pack": builtin_pack,
                                           "rule_version": tool.get("version"),
                                           "cwe": list(reg.weaknesses.get(wid, {}).get("cwe", []))},
                              "file": (tools_dir.relative_to(root) / f"{tool['id']}.json").as_posix()}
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
        if tool.get("evidence") not in TOOL_EVIDENCE:
            reg.errors.append(f"tool {tool['id']}: evidence {tool.get('evidence')!r} is not one of {TOOL_EVIDENCE}")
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
    validate_taxonomy_refs(reg, root)
    validate_licences(reg, root)
    validate_catalog(reg, root)


def validate_licences(reg: Registry, root: Path) -> None:
    """Every rule file has a licence row, and no row ships terms the catalogue does not accept (detection catalogue, step 1.2).

    Imported here rather than at the top because the register's reader reads the rule-file layout from this module: the
    import is one-way at load time and stays that way.
    """
    _rows, errors = read_register(root)
    reg.errors.extend(errors)


def validate_taxonomy_refs(reg: Registry, root: Path) -> None:
    """Every CWE a weakness names has to be one the taxonomy files hold (detection catalogue, step 0.5).

    A weakness record is where the classification lives, so a token nothing can resolve there is the same defect as a
    dangling capability reference: a name in a report that no published list backs. A tree with no readable taxonomy
    fails for the same reason a tree with no readable language vocabulary does, rather than passing on the strength of
    the CWEs it happens not to check.

    Being in the file is not enough where the publisher says the entry must not be used that way: an entry MITRE marks
    vulnerability mapping DISCOURAGED is refused as a weakness's CWE, because a report that maps a finding to a class the
    publisher discourages is a classification the publisher would not stand behind.
    """
    try:
        known = taxonomies(root)
    except TaxonomyUnavailable as exc:
        reg.errors.append(f"taxonomies: {exc}")
        return
    for wk in reg.weaknesses.values():
        for cwe_id in wk.get("cwe", []):
            if not known.is_known_cwe(cwe_id):
                reg.errors.append(f"{wk['id']}: CWE {cwe_id} is not in {CWE_FILE}")
                continue
            if known.mapping_of(cwe_id) == "discouraged":
                reg.errors.append(
                    f"{wk['id']}: CWE {cwe_id} is marked vulnerability mapping DISCOURAGED by MITRE, so it cannot map a "
                    f"weakness record; name the specific weakness it stands for")


class RegistryError(Exception):
    pass


def require_valid(reg: Registry) -> Registry:
    if reg.errors:
        raise RegistryError("; ".join(reg.errors))
    return reg


# --- R1.2: manifests, catalogue consistency and digests -------------------------------------------------------

#: The categories a weakness record sorts by. A category is what a reader groups by; the family that decides how a
#: weakness is judged is a different vocabulary (rule, advisory, iac_setting...), declared by the record in its own
#: ``family`` field and published in ``catalog/families.json``, which is generated from those records. The two
#: vocabularies share no word, and a test holds them apart: a category named after a family is how the field came to
#: mean two things in the first place.
WEAKNESS_CATEGORIES = ("access-control", "configuration", "dependency", "injection", "misconfiguration",
                       "secrets")

SUPPORT_STATES = ("planned", "implemented", "integrated", "functionally_verified", "supported", "unsupported")
CAPABILITY_FIELDS = ("id", "version", "weakness_id", "languages", "tool_id", "tool_version", "rule_id",
                     "applicability", "support_state", "evidence_requirements", "fixtures")

#: The language list of a check that reads every file: a secrets or misconfiguration scanner. It is a sentinel, not a
#: language name, so it is declared here - where a capability record's shape is defined - and resolved in exactly one
#: place (``applicability.file_matches``). It is named in ``catalog/languages.json`` as a sentinel entry with its
#: meaning (#272), and the registry refuses a token the vocabulary does not name (detection catalogue, step 0.7), so it is not a
#: free string that happens to match everything: it cannot be empty, it cannot be mixed with names, and it cannot be
#: anything but a string.
ANY_LANGUAGE = "any"


def file_sha256(path: Path) -> str:
    """The digest of a file's bytes, the same one the snapshot inventory records for it.

    This module owns it: a capability manifest's rules digests and the report's snippet proof have to hash bytes the
    same way, so the review module imports this function instead of keeping a second copy of it.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest_value(digest: str) -> str:
    """The hash a record carries, which is written ``sha256:<hex>`` so a secret scanner does not read it as a key.

    The label is not cosmetic and an allowlist is not the fix. The detector fired on the word "credentials" in one rule
    file's name, not on the hex: a bare hex under a name with no key-like word does not trip it. The label closes the
    finding for any future file name containing key, token, secret, credential, auth, client, password or api, which is
    why it is kept on both sides of the comparison rather than exempting a path.
    """
    return digest.split(":", 1)[1] if digest.startswith("sha256:") else digest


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

    One exception, and only one: ``clean`` may name the shared clean tree for the capability's format, because clean is
    not that check's own claim about its own rule. It is the format's tree, scanned once for every check of the format,
    and a copy per check would be eight trees that drift apart. ``positive``, ``fixed``, ``near_miss`` and the rest stay
    inside the folder: each of those is a statement about this rule and nobody else's.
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
        shared_root = (root / SHARED_CLEAN_DIR).resolve()
        if kind == "clean" and (resolved == shared_root or shared_root in resolved.parents):
            if not resolved.is_dir() or not any(p.is_file() for p in resolved.rglob("*")):
                reg.errors.append(f"{cap['id']}: clean fixture {rel} is a shared clean tree with no files in it")
                continue
            declared[kind] = resolved.relative_to(root.resolve()).as_posix()
            continue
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


def _validate_language_tokens(reg: Registry, root: Path) -> None:
    """Every language token a record declares is one the vocabulary names (detection catalogue, step 0.7).

    Seven records declared ``text``, ``toml`` or ``dockerfile`` and the registry accepted them, so a token nothing
    recognises was a record pointing at nothing: none of them was dead only because each routes by
    ``requires_any_file_named``, and the hole opens the moment routing changes. The vocabulary is the only place a
    token can be defined, and a tree without a readable one cannot answer the question at all, which is an error rather
    than a pass: a catalogue nobody can check is not a validated catalogue.
    """
    try:
        vocabulary = languages(root)
    except LanguagesUnavailable as exc:
        reg.errors.append(f"{LANGUAGES_FILE.as_posix()}: the language vocabulary cannot be read, so no record's "
                          f"languages can be validated ({exc})")
        return
    for cap in reg.capabilities.values():
        for token in cap.get("languages") or []:
            if isinstance(token, str) and not vocabulary.is_declared(token):
                reg.errors.append(f"{cap['id']}: declares language {token!r}, which {LANGUAGES_FILE.as_posix()} "
                                  f"does not name")


def _family_table(root: Path, errors: list[str]) -> dict[str, str] | None:
    """The weakness-to-family mapping the policy reads, or None when the file is missing or unreadable."""
    path = engine_root(root) / "families.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"catalog/families.json: {exc}")
        return None
    entries = doc.get("weaknesses") if isinstance(doc, dict) else None
    if not isinstance(entries, dict):
        errors.append("catalog/families.json: no weaknesses block")
        return None
    return {str(k): str(v) for k, v in entries.items()}


def _validate_weakness_records(reg: Registry, root: Path) -> None:
    """Every weakness declares a category and the family it is judged by, and the published table agrees with it.

    The record is the source for both. A category is what a reader groups by, a family is how the weakness is judged,
    and they are different vocabularies that share no word. ``catalog/families.json`` carries the family definitions and
    a mirror of the mapping generated from these records (``scripts/generate_families.py``), so the mirror disagreeing
    with a record is an error here rather than a table that quietly stopped matching the catalogue.
    """
    families = _family_table(root, reg.errors)
    for wid, weakness in reg.weaknesses.items():
        category = weakness.get("category")
        if not isinstance(category, str) or category not in WEAKNESS_CATEGORIES:
            reg.errors.append(f"{wid}: category {category!r} is not one of {', '.join(WEAKNESS_CATEGORIES)}")
        family = weakness.get("family")
        if not isinstance(family, str) or not family:
            reg.errors.append(f"{wid}: no family, so no predicates would judge it")
            continue
        if families is None:
            continue
        if wid not in families:
            reg.errors.append(f"{wid}: no entry in catalog/families.json, which is generated from these records")
        elif families[wid] != family:
            reg.errors.append(
                f"{wid}: the record says family {family} and catalog/families.json says {families[wid]}; regenerate the "
                f"file from the records (scripts/generate_families.py)")


def validate_catalog(reg: Registry, root: Path) -> None:
    """Check-folder integrity, capability shape, and the cross-references the per-record checks cannot see."""
    _validate_language_tokens(reg, root)
    _validate_weakness_records(reg, root)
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
        # The bar, enforced where it binds rather than only in the test suite (detection catalogue, step 0.6). A record that says
        # it can produce a proved finding owes the four trees and a scan record naming where the proof is, and the
        # refusal names the kind that is missing: the test suite is the fast signal, this is the authority, because
        # every process loads the registry before it scans anything.
        if cap.get("support_state") in PROVEN_STATES:
            state = cap["support_state"]
            for kind in BAR_FIXTURE_KINDS:
                rel = cap.get("fixtures", {}).get(kind)
                if rel is None:
                    reg.errors.append(f"{cap['id']}: {state} without a {kind} fixture")
                    continue
                d = root / rel
                if not d.is_dir() or not any(p.is_file() for p in d.rglob("*")):
                    reg.errors.append(f"{cap['id']}: {state} with a missing or empty {kind} fixture")
            scan = cap.get("proof_scan")
            if not scan:
                reg.errors.append(f"{cap['id']}: {state} without a proof_scan record")
            elif not (root / scan).is_file():
                reg.errors.append(f"{cap['id']}: proof_scan {scan} does not exist")


def config_digest(reg: Registry, tool_id: str, checks: Iterable[str], root: Path | None = None) -> str:
    """The digest a tool run is recorded with: the tool and every check the run can report on, by check digest.

    A pack used to be the unit: one folder of rules a tool read as a whole, and its manifest was the identity. A check
    owns its rules now, so a run's identity is the identity of the checks in it, taken one by one. A run with no checks
    planned still gets a digest, of the tool alone, so the column is never empty and never borrows another run's.
    """
    root = root or repo_root()
    doc = {"tool": {"id": tool_id, "version": reg.tools[tool_id].get("version")},
           "checks": {cid: capability_digest(reg, cid, root) for cid in sorted(checks)}}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capability_digest(reg: Registry, capability_id: str, root: Path | None = None) -> str:
    """Identity of a check as it ran: the capability record, its tool and exact tool version, the digest of its rule
    file and the weakness definition version. A change in any of them changes the digest, so a comparison across runs
    can tell whether the check itself changed (Blueprint 05, 'Evidence and comparison procedure').

    The rules are digested from the check's own record, which lists them by digest, and the registry validates those
    digests when it loads, so this needs no disk.
    """
    root = root or repo_root()
    cap = reg.capabilities[capability_id]
    tool = reg.tools[cap["tool_id"]]
    wk = reg.weaknesses[cap["weakness_id"]]
    # The record lists the check's rule files by digest. A rule built into a reviewed tool has no rule file, and its
    # record carries no rule list, so there is nothing to digest.
    rule_digests = dict(cap["rules"]) if cap.get("rules") else {}
    doc = {"capability": cap, "tool_id": tool["id"], "tool_version": tool.get("version"),
           "rule_digests": rule_digests, "weakness_source_version": wk.get("source_version")}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
def rule_fingerprint(reg: Registry, capability_id: str, rule_id: str) -> str:
    """The digest of one rule as the registry holds it now, for the observation row that names it.

    The fingerprint is per observation, not per capability, because a check can ship several rules and an engine's rule
    edit has to be visible on the rows that rule produced. It covers the tool, the tool's exact version, the rule id and
    the digests of the rule files the check's record lists, so a rule edit, a tool bump and an alias collapse each
    change the value a new row carries while a row written before the change keeps its own.
    """
    cap = reg.capabilities[capability_id]
    tool = reg.tools[cap["tool_id"]]
    doc = {"tool_id": tool["id"], "tool_version": tool.get("version"), "rule_id": rule_id,
           "rule_digests": dict(cap["rules"]) if cap.get("rules") else {}}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


