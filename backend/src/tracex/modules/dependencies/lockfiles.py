"""Lockfile detection and inventory for the ecosystems the engine names.

Which file names exist is data: ``catalog/ecosystems.json`` lists them per ecosystem, and this module reads that rather
than a list of its own. It knows the formats, npm family (v1-v3), yarn classic and Berry, pnpm (v5-v9), the PyPI
formats, and the Go, Cargo and Maven ones, and it picks the parser by the ecosystem the file name belongs to.

OSV-Scanner does the advisory matching and reads the lockfile itself; this module decides whether the dependency
task applies at all and records what was inventoried, so the report can say "N packages from M lockfiles" or
"no lockfile, dependency task skipped" from our own evidence. It only reads text: nothing is executed.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree import ElementTree

from tracex.deterministic.vocabulary import ecosystems, is_lockfile


class LockfileError(ValueError):
    pass


@dataclass(frozen=True)
class Inventory:
    path: str
    lockfile_version: int
    packages: tuple[tuple[str, str], ...]  # sorted, unique (name, version)


def find_lockfiles(paths: list[str]) -> list[str]:
    return sorted(p for p in paths if is_lockfile(p))


def parse_npm_lock(path: str, text: str) -> Inventory:
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise LockfileError(f"{path}: not valid JSON") from exc
    if not isinstance(doc, dict):
        raise LockfileError(f"{path}: unexpected top level")
    version = doc.get("lockfileVersion", 1)
    if type(version) is not int or version not in (1, 2, 3):
        raise LockfileError(f"{path}: unsupported lockfileVersion {version!r}")
    found: set[tuple[str, str]] = set()
    if version in (2, 3) and "packages" in doc:
        if not isinstance(doc["packages"], dict):
            raise LockfileError(f"{path}: expected a packages map")
        for key, info in doc["packages"].items():
            if not isinstance(info, dict):
                raise LockfileError(f"{path}: expected a package record")
            if not key or info.get("link") or "node_modules/" not in key:
                continue  # "" is the root project; links point at workspace folders
            name = info.get("name", key.rsplit("node_modules/", 1)[-1])
            if not isinstance(name, str) or not name.strip():
                raise LockfileError(f"{path}: invalid package name")
            if "version" in info and not isinstance(info["version"], str):
                raise LockfileError(f"{path}: invalid package version")
            if info.get("version"):
                found.add((name, info["version"]))
    elif version in (1, 2) and "dependencies" in doc:
        _walk_v1(doc["dependencies"], found)
    else:
        raise LockfileError(f"{path}: missing package inventory")
    return Inventory(path, version, tuple(sorted(found)))


def _walk_v1(deps: object, found: set[tuple[str, str]]) -> None:
    if not isinstance(deps, dict):
        raise LockfileError("expected a dependencies map")
    for name, info in deps.items():
        if not name.strip() or not isinstance(info, dict):
            raise LockfileError("invalid dependency record")
        if "version" in info and not isinstance(info["version"], str):
            raise LockfileError("invalid dependency version")
        if info.get("version"):
            found.add((name, info["version"]))
        if "dependencies" in info:
            _walk_v1(info["dependencies"], found)


def parse_lockfile(path: str, text: str) -> Inventory:
    """Pick the parser by the format the engine names for this file. Every parser only reads text: nothing in a lockfile
    is executed or fetched, and a name the engine does not know is refused rather than parsed as npm."""
    vocabulary = ecosystems()
    fmt = vocabulary.format_of(PurePosixPath(path).name)
    if fmt is None:
        raise LockfileError(f"{path}: not a lockfile the engine knows")
    parser = PARSERS.get(fmt)
    if parser is None:
        raise LockfileError(f"{path}: the engine names format {fmt} and no parser reads it")
    return parser(path, text)


_PYPI_NAME = r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?"
_PYPI_PIN = re.compile(r"^(" + _PYPI_NAME + r")(?:\[[^\]]+\])?\s*==\s*([^*\s;#,]+)(?=$|[\s;#])")
_PINNED_VERSION = re.compile(r"^==\s*([^*\s;#,]+)$")


def _normalised(path: str, pins: set[tuple[str, str]]) -> Inventory:
    normalized = {(re.sub(r"[-_.]+", "-", name).lower(), version) for name, version in pins}
    return Inventory(path, 1, tuple(sorted(normalized)))


def parse_requirements(path: str, text: str) -> Inventory:
    """Inventory literal versions from a requirements file. Never follow includes, consult indexes or evaluate markers."""
    pins: set[tuple[str, str]] = set()
    text = re.sub(r"\\\r?\n", " ", text)
    for line in text.splitlines():
        match = _PYPI_PIN.match(line.strip())
        if match:
            pins.add((match[1], match[2]))
    return _normalised(path, pins)


def parse_poetry(path: str, text: str) -> Inventory:
    """Inventory the locked packages of a Poetry lockfile, skipping any that came from another source."""
    try:
        packages = tomllib.loads(text).get("package", [])
    except (ValueError, RecursionError) as exc:
        raise LockfileError(f"{path}: not a valid Poetry lockfile") from exc
    if not isinstance(packages, list):
        raise LockfileError(f"{path}: unexpected Poetry package list")
    pins = {(pkg["name"], pkg["version"]) for pkg in packages if isinstance(pkg, dict)
            and isinstance(pkg.get("name"), str) and isinstance(pkg.get("version"), str)
            and "source" not in pkg}
    return _normalised(path, pins)


def parse_pipfile(path: str, text: str) -> Inventory:
    """Inventory the pinned versions in a Pipfile lockfile, every category, nothing unpinned."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise LockfileError(f"{path}: not a valid Pipfile lockfile") from exc
    if not isinstance(doc, dict):
        raise LockfileError(f"{path}: unexpected Pipfile structure")
    pins: set[tuple[str, str]] = set()
    for category, packages in doc.items():
        if category == "_meta" or not isinstance(packages, dict):
            continue
        for name, pkg in packages.items():
            version = pkg.get("version") if isinstance(pkg, dict) else None
            match = _PINNED_VERSION.fullmatch(version) if isinstance(version, str) else None
            if match:
                pins.add((name, match[1]))
    return _normalised(path, pins)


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
    """Yarn classic (v1, `version "1.2.3"`) and Berry (`version: 1.2.3` plus a `__metadata` block)."""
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
        raise LockfileError(f"{path}: not a valid yarn lockfile")
    return Inventory(path, 2 if berry else 1, tuple(sorted(found)))


_PNPM_V5 = re.compile(r"^/?((?:@[^/]+/)?[^/@]+)/(\d[^/_()]*)")
_PNPM_AT = re.compile(r"^/?((?:@[^/@]+/)?[^/@]+)@(\d[^()_]*)")


def parse_pnpm_lock(path: str, text: str) -> Inventory:
    """pnpm lockfile: package keys are `/name/1.0.0` (v5), `/name@1.0.0` (v6) or `name@1.0.0` (v7-v9), with an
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


def parse_go_sum(path: str, text: str) -> Inventory:
    """The Go checksum file: one ``module version hash`` line per module, and a second line for its ``go.mod``.

    The ``go.mod`` line carries no module version of its own, so it is skipped rather than counted as a package: the
    line for the module itself already holds the version. A checksum file that parses to nothing is an error, not an empty
    inventory, because a dependency scan that reports zero packages from a file full of hashes is a false clean.
    """
    found: set[tuple[str, str]] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 3 or not parts[1].startswith("v"):
            continue
        module, version = parts[0], parts[1]
        if version.endswith("/go.mod"):
            continue
        found.add((module, version))
    if not found and text.strip():
        raise LockfileError(f"{path}: no module version line")
    return Inventory(path, 1, tuple(sorted(found)))


def parse_cargo_lock(path: str, text: str) -> Inventory:
    """The Cargo lockfile: TOML, one ``[[package]]`` table per crate, with ``name`` and ``version``."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise LockfileError(f"{path}: not valid TOML") from exc
    packages = doc.get("package")
    if not isinstance(packages, list):
        raise LockfileError(f"{path}: no package table")
    version = doc.get("version", 1)
    if not isinstance(version, int):
        raise LockfileError(f"{path}: unexpected version {version!r}")
    found = {(entry["name"], entry["version"]) for entry in packages
             if isinstance(entry, dict) and isinstance(entry.get("name"), str)
             and isinstance(entry.get("version"), str)}
    return Inventory(path, version, tuple(sorted(found)))


def parse_maven_pom(path: str, text: str) -> Inventory:
    """The Maven build file: its dependency blocks, and the ones its dependency management pins.

    Maven resolves versions at build time and writes no lockfile, so the pom's own declarations are the set there is,
    and the capability that reads it says so in its limitations. A version that is a property reference (``${...}``) is
    not a resolved version, so it is skipped rather than recorded as a package at a version nothing can be matched to.
    """
    # The same two guards the pnpm reader carries, and for the same reason: the reader is handed the whole file, and
    # nothing upstream caps it. A pom is small, so a large one is refused rather than parsed.
    if len(text) > 4_000_000 or text.count("&") > 20000:
        raise LockfileError(f"{path}: too large to read")
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise LockfileError(f"{path}: a document type or entity declaration is not accepted")
    # The text is an uploaded snapshot, no entity declaration is accepted above, and a parse failure raises LockfileError.
    try:
        root = ElementTree.fromstring(text)  # noqa: S314
    except ElementTree.ParseError as exc:
        raise LockfileError(f"{path}: not valid XML") from exc
    found: set[tuple[str, str]] = set()
    for element in root.iter():
        if not isinstance(element.tag, str) or not element.tag.endswith("dependency"):
            continue
        fields = {child.tag.rsplit("}", 1)[-1]: (child.text or "").strip()
                  for child in element if isinstance(child.tag, str)}
        group, artifact, version = fields.get("groupId"), fields.get("artifactId"), fields.get("version")
        if group and artifact and version and "${" not in version:
            found.add((f"{group}:{artifact}", version))
    if not found and text.strip():
        raise LockfileError(f"{path}: no dependency with a resolved version")
    return Inventory(path, 1, tuple(sorted(found)))


#: One parser per format ``catalog/ecosystems.json`` can name. A lockfile whose format has no parser here is a
#: vocabulary the code cannot read, so this mapping is the contract between the data and the code, and a test holds the
#: two together: every format the data names has a parser, and no parser is orphaned.
PARSERS: dict[str, Callable[[str, str], Inventory]] = {
    "npm": parse_npm_lock, "yarn": parse_yarn_lock, "pnpm": parse_pnpm_lock,
    "requirements": parse_requirements, "poetry": parse_poetry, "pipfile": parse_pipfile,
    "gosum": parse_go_sum, "cargo": parse_cargo_lock, "pom": parse_maven_pom,
}
