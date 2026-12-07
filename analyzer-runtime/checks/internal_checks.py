#!/usr/bin/python3
"""TOOL-003 internal reviewed checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

Checks (each has a capability, fixtures and a weakness record in the repository):
  ic.npm.lifecycle-script           package.json defines preinstall, install or postinstall
  ic.npm.unpinned-dependency-range  a dependency range is "*", "latest", "x" or empty
  ic.npm.non-registry-dependency    a dependency is a git, URL, file or link source instead of a registry version
  ic.npm.insecure-lockfile-source   a lockfile resolves a package over http:// or git:// (no TLS)
  ic.npm.insecure-npmrc             .npmrc turns TLS verification off or uses an http:// registry
  ic.pypi.install-hook              setup.py defines a cmdclass hook, or pyproject.toml declares one
  ic.pypi.unpinned-dependency-range a requirement has no version specifier at all
  ic.pypi.non-registry-dependency   a requirement is a URL, a VCS source, a local path or an editable install
  ic.pypi.insecure-index-url        a pip config or a requirements option names an http:// index or trusts a host
  ic.pypi.insecure-lockfile-source  a lockfile resolves an artifact over http:// or git://
Output: {"results": [{check_id, path, start, end}], "scanned": [paths], "parse_errors": [paths]}.
Reports locators only, never file content.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LIFECYCLE = ("preinstall", "install", "postinstall")
DEP_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
UNPINNED = {"*", "latest", "x", ""}
SKIP_DIRS = {"node_modules", ".git"}
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml"}
PYPI_LOCKFILES = {"poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock"}
PIP_CONFIGS = {"pip.conf", "pip.ini"}
PYPI_REQUIREMENTS = re.compile(r"^requirements[^/]*\.txt$", re.IGNORECASE)
PYPI_SKIP_DIRS = {"site-packages", ".venv", "venv", "build", "dist"}
NON_REGISTRY = re.compile(r"^(git\+|git://|github:|gitlab:|bitbucket:|gist:|https?://|file:|link:|\.{1,2}/|/|[\w.-]+/[\w.-]+(#.*)?$)", re.IGNORECASE)
INSECURE_SOURCE = re.compile(r'(resolved|tarball)"?\s*[:=]?\s*"?(http://|git://|git\+http://)', re.IGNORECASE)
INSECURE_NPMRC = re.compile(r"^\s*(strict-ssl\s*=\s*false|(@[\w.-]+:)?registry\s*=\s*[\"']?http://)", re.IGNORECASE)
PYPI_INSECURE_SOURCE = re.compile(r'(url|resolved|tarball)"?\s*[:=]\s*"?(http://|git://|git\+http://)', re.IGNORECASE)
PIP_INSECURE_INDEX = re.compile(r"^\s*(-{0,2}(extra-)?index-url|-i)\s*[=: ]\s*[\"']?http://", re.IGNORECASE)
PIP_TRUSTED_HOST = re.compile(r"^\s*-{0,2}trusted-host\s*[=: ]", re.IGNORECASE)
PYPI_HOOK = re.compile(r"\bcmdclass\s*=")
PYPI_DIRECT = re.compile(r"^(https?://|git\+|git://|hg\+|svn\+|bzr\+|file:|\.{1,2}/|/)", re.IGNORECASE)


def _line_of(lines: list[str], key: str, after: int) -> int:
    pat = re.compile(r'^\s*,?\s*"' + re.escape(key) + r'"\s*:')
    for i in range(max(after, 0), len(lines)):
        if pat.match(lines[i]):
            return i + 1
    return max(after, 0) + 1


def check_package(rel: str, text: str) -> tuple[list[dict], bool]:
    try:
        doc = json.loads(text)
    except ValueError:
        return [], False
    if not isinstance(doc, dict):
        return [], True
    lines = text.splitlines()
    out: list[dict] = []
    scripts = doc.get("scripts")
    if isinstance(scripts, dict):
        base = _line_of(lines, "scripts", 0) - 1
        for name in LIFECYCLE:
            if name in scripts:
                ln = _line_of(lines, name, base)
                out.append({"check_id": "ic.npm.lifecycle-script", "path": rel, "start": ln, "end": ln})
    for section in DEP_SECTIONS:
        deps = doc.get(section)
        if not isinstance(deps, dict):
            continue
        base = _line_of(lines, section, 0) - 1
        for name, rng in deps.items():
            if isinstance(rng, str) and rng.strip().lower() in UNPINNED:
                ln = _line_of(lines, name, base)
                out.append({"check_id": "ic.npm.unpinned-dependency-range", "path": rel, "start": ln, "end": ln})
            elif isinstance(rng, str) and not rng.strip().lower().startswith(("npm:", "workspace:")) \
                    and NON_REGISTRY.match(rng.strip()):
                ln = _line_of(lines, name, base)
                out.append({"check_id": "ic.npm.non-registry-dependency", "path": rel, "start": ln, "end": ln})
    return out, True


def check_lines(rel: str, text: str, pattern: re.Pattern[str], check_id: str) -> list[dict]:
    """One result per matching line. Reports the line number only, never the line."""
    return [{"check_id": check_id, "path": rel, "start": n, "end": n}
            for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]


def _hit(check_id: str, rel: str, line: int) -> dict:
    return {"check_id": check_id, "path": rel, "start": line, "end": line}


def _find_line(lines: list[str], needle: str) -> int:
    """The 1-based line the text of a parsed value sits on, or 1 when it cannot be found."""
    for n, line in enumerate(lines, 1):
        if needle in line:
            return n
    return 1


def _classify_requirement(spec: str) -> str | None:
    """Which pypi check a requirement line is for, or None when it is a pinned registry version."""
    if PYPI_DIRECT.match(spec) or " @ " in spec:
        return "ic.pypi.non-registry-dependency"
    name_part = spec.split(";")[0].strip()  # drop an environment marker
    if not re.search(r"[=<>!~]", name_part):
        return "ic.pypi.unpinned-dependency-range"
    return None


def check_requirements(rel: str, text: str) -> list[dict]:
    """One result per requirement line that is unpinned, from a non-registry source, or sets an insecure index."""
    out: list[dict] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-e ", "--editable")):
            out.append(_hit("ic.pypi.non-registry-dependency", rel, n))
            continue
        if line.startswith("-"):
            if PIP_INSECURE_INDEX.match(line) or PIP_TRUSTED_HOST.match(line):
                out.append(_hit("ic.pypi.insecure-index-url", rel, n))
            continue
        spec = line.split(" #")[0].strip()
        found = _classify_requirement(spec)
        if found:
            out.append(_hit(found, rel, n))
    return out


def check_pip_config(rel: str, text: str) -> list[dict]:
    return [hit for n, line in enumerate(text.splitlines(), 1)
            for hit in ([_hit("ic.pypi.insecure-index-url", rel, n)]
                        if PIP_INSECURE_INDEX.match(line) or PIP_TRUSTED_HOST.match(line) else [])]


def check_pyproject(rel: str, text: str) -> tuple[list[dict], bool]:
    """Dependencies, build requirements and the setuptools cmdclass table, read with tomllib."""
    try:
        import tomllib
    except ImportError:  # pragma: no cover - the sandbox image carries it, and a tree without it says so
        return [], False
    try:
        doc = tomllib.loads(text)
    except Exception:  # noqa: BLE001 - any TOML error means this file was not read, and the caller records that
        return [], False
    if not isinstance(doc, dict):
        return [], False
    lines = text.splitlines()
    out: list[dict] = []
    project = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    deps: list[str] = [d for d in project.get("dependencies", []) or [] if isinstance(d, str)]
    for group in (project.get("optional-dependencies") or {}).values():
        deps += [d for d in group or [] if isinstance(d, str)]
    build = doc.get("build-system") if isinstance(doc.get("build-system"), dict) else {}
    deps += [d for d in build.get("requires", []) or [] if isinstance(d, str)]
    for dep in deps:
        found = _classify_requirement(dep)
        if found:
            out.append(_hit(found, rel, _find_line(lines, dep)))
    tool = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
    setuptools = tool.get("setuptools") if isinstance(tool.get("setuptools"), dict) else {}
    if setuptools.get("cmdclass"):
        out.append(_hit("ic.pypi.install-hook", rel, _find_line(lines, "cmdclass")))
    return out, True


def check_setup_py(rel: str, text: str) -> list[dict]:
    """An install-time hook in setup.py, reported by line. Nothing is executed and nothing else is parsed."""
    return check_lines(rel, text, PYPI_HOOK, "ic.pypi.install-hook")


def main(src: Path, dest: Path) -> int:
    results: list[dict] = []
    scanned: list[str] = []
    bad: list[str] = []
    for p in sorted(src.rglob("package.json")):
        rel = p.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or p.is_symlink() or not p.is_file():
            continue
        found, parsed = check_package(rel.as_posix(), p.read_text(encoding="utf-8", errors="replace"))
        (scanned if parsed else bad).append(rel.as_posix())
        results += found
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or p.is_symlink() or not p.is_file():
            continue
        if PYPI_SKIP_DIRS & set(rel.parts):
            continue
        name = p.name
        if not (name in LOCKFILES or name == ".npmrc" or name in PYPI_LOCKFILES or name in PIP_CONFIGS
                or PYPI_REQUIREMENTS.match(name) or (rel.parent.name == "requirements" and p.suffix == ".txt")
                or name in ("pyproject.toml", "setup.py")):
            continue  # only the files a check reads are opened
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.name in LOCKFILES:
            results += check_lines(rel.as_posix(), text, INSECURE_SOURCE, "ic.npm.insecure-lockfile-source")
            scanned.append(rel.as_posix())
        elif p.name == ".npmrc":
            results += check_lines(rel.as_posix(), text, INSECURE_NPMRC, "ic.npm.insecure-npmrc")
            scanned.append(rel.as_posix())
        elif p.name in PYPI_LOCKFILES:
            results += check_lines(rel.as_posix(), text, PYPI_INSECURE_SOURCE, "ic.pypi.insecure-lockfile-source")
            scanned.append(rel.as_posix())
        elif p.name in PIP_CONFIGS:
            results += check_pip_config(rel.as_posix(), text)
            scanned.append(rel.as_posix())
        elif PYPI_REQUIREMENTS.match(p.name) or (rel.parent.name == "requirements" and p.suffix == ".txt"):
            results += check_requirements(rel.as_posix(), text)
            scanned.append(rel.as_posix())
        elif p.name == "pyproject.toml":
            found, parsed = check_pyproject(rel.as_posix(), text)
            (scanned if parsed else bad).append(rel.as_posix())
            results += found
        elif p.name == "setup.py":
            results += check_setup_py(rel.as_posix(), text)
            scanned.append(rel.as_posix())
    dest.write_text(json.dumps({"results": results, "scanned": scanned, "parse_errors": bad}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
