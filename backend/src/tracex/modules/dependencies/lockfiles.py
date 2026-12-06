"""Lockfile detection and inventory: package-lock.json (v1-v3), yarn.lock (classic and Berry), pnpm-lock.yaml (v5-v9).

OSV-Scanner does the advisory matching and reads the lockfile itself; this module decides whether the dependency
task applies at all and records what was inventoried, so the report can say "N packages from M lockfiles" or
"no lockfile, dependency task skipped" from our own evidence. It only reads JSON: nothing is executed.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import PurePosixPath

NPM_LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json")
YARN_LOCKFILES = ("yarn.lock",)
PNPM_LOCKFILES = ("pnpm-lock.yaml",)
OTHER_LOCKFILES = YARN_LOCKFILES + PNPM_LOCKFILES
PYPI_FILES = ("requirements.txt", "poetry.lock", "Pipfile.lock")
SUPPORTED = NPM_LOCKFILES + OTHER_LOCKFILES + PYPI_FILES
DEPENDENCY_DIRS = {"node_modules", ".git", ".venv", "venv", "__pypackages__", "site-packages"}


class LockfileError(ValueError):
    pass


@dataclass(frozen=True)
class Inventory:
    path: str
    lockfile_version: int
    packages: tuple[tuple[str, str], ...]  # sorted, unique (name, version)


def is_lockfile(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return bool(parts) and parts[-1] in SUPPORTED and not DEPENDENCY_DIRS.intersection(parts[:-1])


def find_lockfiles(paths: list[str]) -> list[str]:
    return sorted(p for p in paths if is_lockfile(p))


def parse_npm_lock(path: str, text: str) -> Inventory:
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise LockfileError(f"{path}: not valid JSON") from exc
    if not isinstance(doc, dict):
        raise LockfileError(f"{path}: unexpected top level")
    version = doc.get("lockfileVersion", 1)
    if version not in (1, 2, 3):
        raise LockfileError(f"{path}: unsupported lockfileVersion {version!r}")
    found: set[tuple[str, str]] = set()
    if version in (2, 3) and isinstance(doc.get("packages"), dict):
        for key, info in doc["packages"].items():
            if not key or not isinstance(info, dict) or info.get("link"):
                continue  # "" is the root project; links point at workspace folders
            name = info.get("name") or key.rsplit("node_modules/", 1)[-1]
            if isinstance(info.get("version"), str) and "node_modules/" in key:
                found.add((name, info["version"]))
    else:  # v1, and v2 files that also carry the v1 tree
        _walk_v1(doc.get("dependencies"), found)
    return Inventory(path, version, tuple(sorted(found)))


def _walk_v1(deps: object, found: set[tuple[str, str]]) -> None:
    if not isinstance(deps, dict):
        return
    for name, info in deps.items():
        if isinstance(info, dict):
            if isinstance(info.get("version"), str):
                found.add((name, info["version"]))
            _walk_v1(info.get("dependencies"), found)


def parse_lockfile(path: str, text: str) -> Inventory:
    """Pick the parser by file name. Every parser only reads text; nothing in a lockfile is executed or fetched."""
    base = PurePosixPath(path).name
    if base in YARN_LOCKFILES:
        return parse_yarn_lock(path, text)
    if base in PNPM_LOCKFILES:
        return parse_pnpm_lock(path, text)
    if base in PYPI_FILES:
        return parse_pypi(path, text)
    return parse_npm_lock(path, text)


_PYPI_NAME = r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?"
_PYPI_PIN = re.compile(r"^(" + _PYPI_NAME + r")(?:\[[^\]]+\])?\s*==\s*([^*\s;#,]+)(?=$|[\s;#])")
_PINNED_VERSION = re.compile(r"^==\s*([^*\s;#,]+)$")


def parse_pypi(path: str, text: str) -> Inventory:
    """Inventory literal versions. Never follow includes, consult package indexes or evaluate markers."""
    filename = PurePosixPath(path).name
    pins: set[tuple[str, str]] = set()
    if filename == "requirements.txt":
        text = re.sub(r"\\\r?\n", " ", text)
        for line in text.splitlines():
            match = _PYPI_PIN.match(line.strip())
            if match:
                pins.add((match[1], match[2]))
    elif filename == "poetry.lock":
        try:
            packages = tomllib.loads(text).get("package", [])
        except (ValueError, RecursionError) as exc:
            raise LockfileError(f"{path}: not valid Poetry lockfile") from exc
        if not isinstance(packages, list):
            raise LockfileError(f"{path}: unexpected Poetry package list")
        pins.update((pkg["name"], pkg["version"]) for pkg in packages if isinstance(pkg, dict)
                    and isinstance(pkg.get("name"), str) and isinstance(pkg.get("version"), str)
                    and "source" not in pkg)
    else:
        try:
            doc = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise LockfileError(f"{path}: not valid Pipfile lockfile") from exc
        if not isinstance(doc, dict):
            raise LockfileError(f"{path}: unexpected Pipfile structure")
        for category, packages in doc.items():
            if category == "_meta" or not isinstance(packages, dict):
                continue
            for name, pkg in packages.items():
                version = pkg.get("version") if isinstance(pkg, dict) else None
                match = _PINNED_VERSION.fullmatch(version) if isinstance(version, str) else None
                if match:
                    pins.add((name, match[1]))
    normalized = {(re.sub(r"[-_.]+", "-", name).lower(), version) for name, version in pins}
    return Inventory(path, 1, tuple(sorted(normalized)))


_YARN_VERSION = re.compile(r'^\s{2}version:?\s+"?([^"\s]+)"?\s*$')


def _yarn_names(header: str) -> list[str]:
    names = []
    for part in header.rstrip(":").split(","):
        spec = part.strip().strip('"')
        at = spec.rfind("@", 1)  # the first character may be the scope marker
        if at > 0:
            names.append(spec[:at])
    return names


def parse_yarn_lock(path: str, text: str) -> Inventory:
    """yarn.lock classic (v1, `version "1.2.3"`) and Berry (`version: 1.2.3` plus a `__metadata` block)."""
    found: set[tuple[str, str]] = set()
    names: list[str] = []
    berry = "__metadata:" in text
    entries = 0
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if not raw.startswith(" "):
            names = [] if raw.startswith("__metadata") else _yarn_names(raw)
            if names:
                entries += 1
            continue
        m = _YARN_VERSION.match(raw)
        if m and names:
            # a Berry workspace package carries `version: 0.0.0-use.local` and is the project itself, not a dependency
            if "use.local" not in m.group(1):
                for n in names:
                    found.add((n, m.group(1)))
            names = []
    if not found and entries == 0 and text.strip() and not berry:
        raise LockfileError(f"{path}: not a yarn.lock")
    return Inventory(path, 2 if berry else 1, tuple(sorted(found)))


_PNPM_V5 = re.compile(r"^/?((?:@[^/]+/)?[^/@]+)/(\d[^/_()]*)")
_PNPM_AT = re.compile(r"^/?((?:@[^/@]+/)?[^/@]+)@(\d[^()_]*)")


def parse_pnpm_lock(path: str, text: str) -> Inventory:
    """pnpm-lock.yaml: package keys are `/name/1.0.0` (v5), `/name@1.0.0` (v6) or `name@1.0.0` (v7-v9), with an
    optional peer suffix. Entries from other registries (git, tarball, link) are not npm versions and are skipped."""
    import yaml  # PyYAML is already a pinned dependency

    if len(text) > 4_000_000 or text.count("&") > 20000:
        raise LockfileError(f"{path}: too large to read")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise LockfileError(f"{path}: not valid YAML") from exc
    if not isinstance(doc, dict):
        raise LockfileError(f"{path}: unexpected top level")
    version = str(doc.get("lockfileVersion", "5"))
    lead = re.match(r"\d+", version)
    major = int(lead.group(0)) if lead else 0
    if major not in (5, 6, 7, 8, 9):
        raise LockfileError(f"{path}: unsupported lockfileVersion {version!r}")
    pkgs = doc.get("packages") or {}
    if not isinstance(pkgs, dict):
        raise LockfileError(f"{path}: packages is not a mapping")
    found: set[tuple[str, str]] = set()
    for key in pkgs:
        k = str(key)
        m = (_PNPM_AT.match(k) if major >= 6 else None) or _PNPM_V5.match(k) or _PNPM_AT.match(k)
        if m:
            found.add((m.group(1), m.group(2)))
    return Inventory(path, major, tuple(sorted(found)))
