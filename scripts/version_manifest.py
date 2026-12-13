"""Version and licence manifest.

generate  Resolve the dependency closure of backend/pyproject.toml in the CURRENT environment, write
          backend/requirements.lock with the sha256 of every published file of every pin (it asks PyPI's JSON API,
          so it needs network), read package-lock.json and the CI tool pins, and write
          docs/foundation/version-manifest.json (needs an installed environment and `npm install` done).
check     Needs only committed files. Fails when the manifest, lock files and CI pins disagree, or when a
          licence is not allowed by configs/licence-policy.json and has no recorded review.

Licences here come from package metadata. They are a first filter, not legal advice (ADR-012).
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/foundation/version-manifest.json"
LOCK = ROOT / "backend/requirements.lock"
NPM_LOCK = ROOT / "frontend/package-lock.json"
POLICY = ROOT / "configs/licence-policy.json"
CI = ROOT / ".github/workflows/ci.yml"
TOOL_RECORDS = ROOT / "catalog/tools"


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def direct_python() -> list[str]:
    import tomllib
    proj = tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]
    return list(proj["dependencies"]) + list(proj["optional-dependencies"]["dev"])


def closure(roots: list[str]) -> dict[str, str]:
    """Every distribution the project needs, extras and platform markers resolved rather than skipped.

    ``uvicorn[standard]`` needs what its extra brings and a requirement that only applies on another platform is not
    needed here, and the lock is what the image installs. Dropping every requirement whose marker mentions an extra is
    why ``httptools``, ``uvloop`` and ``watchfiles`` were missing from a lock that installs uvicorn, and
    ``psycopg-binary`` from one that installs ``psycopg[binary]``: uvicorn then ran without its uvloop and httptools
    fast path. The marker is evaluated against the extras asked for on that distribution, so a package seen first
    without an extra is expanded again when a later requirement asks for one.
    """
    seen: dict[str, str] = {}
    expanded: dict[str, set[str]] = {}
    todo: list[tuple[str, frozenset[str]]] = []
    for root in roots:
        req = Requirement(root)
        todo.append((req.name, frozenset(req.extras)))
    while todo:
        name, extras = todo.pop()
        key = norm(name)
        asked = expanded.setdefault(key, set())
        new = set(extras) - asked
        if key in seen and not new:
            continue
        if key not in seen:
            try:
                dist = metadata.distribution(key)
            except metadata.PackageNotFoundError:
                continue  # optional or platform-specific requirement that is not installed here
            seen[key] = dist.version
        asked |= new
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker is not None and not any(req.marker.evaluate({"extra": e}) for e in (new or {""})):
                continue
            todo.append((req.name, frozenset(req.extras)))
    return seen


def py_licence(name: str) -> str:
    md = metadata.distribution(name).metadata
    expr = md.get("License-Expression")
    if expr:
        return expr
    lic = (md.get("License") or "").strip()
    if lic and len(lic) < 60 and "\n" not in lic:
        return lic
    cls = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    return "; ".join(cls) if cls else "UNKNOWN"


def npm_packages() -> dict[str, dict[str, str]]:
    lock = json.loads(NPM_LOCK.read_text())
    out = {}
    for path, info in lock["packages"].items():
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        out[name] = {"version": info["version"], "license": info.get("license", "UNKNOWN") if isinstance(info.get("license"), str) else "UNKNOWN"}
    return dict(sorted(out.items()))


def ci_tool_pins() -> dict[str, str]:
    """The analyzer versions the pipeline installs: the records' own, plus what CI still pins itself.

    The versions used to be scraped out of the workflow, which meant this manifest read a copy - and a copy that went
    away the moment the workflow stopped restating them. The analyzer pins live in ``catalog/tools/<id>.json`` (the
    source the worker image, the Makefile and the CI installs all read), so the manifest reads them there too, and only
    the pip tools CI pins in its own steps are still read from the workflow.
    """
    pins = {record["id"]: record["version"]
            for record in (json.loads(path.read_text(encoding="utf-8")) for path in sorted(TOOL_RECORDS.glob("*.json")))
            if record.get("binary")}
    text = CI.read_text()
    pins.update({m.group(1): m.group(2) for m in re.finditer(r"pip install ([A-Za-z0-9_-]+)==([0-9][^\s]*)", text)})
    return pins


def file_hashes(name: str, version: str) -> list[str]:
    """The sha256 of every file PyPI publishes for this release, sorted.

    Hash-pinned installs need the digest of the file pip will actually download, and a release publishes a wheel per
    platform plus an sdist, so every published digest is listed and pip matches the one it picked. The JSON API is the
    only place that carries them; installed metadata does not, which is why hashes added by hand used to be lost.
    """
    import urllib.request

    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - a fixed https URL
        data = json.loads(response.read())
    digests = {f["digests"]["sha256"] for f in data.get("urls", []) if f.get("digests", {}).get("sha256")}
    if not digests:
        raise SystemExit(f"no published file digest for {name}=={version}; refusing to write a lock that cannot be hash-checked")
    return sorted(digests)


def write_lock(py: dict[str, str], hashes: dict[str, list[str]] | None = None) -> None:
    lines = []
    for n, v in sorted(py.items()):
        if hashes is None:
            lines.append(f"{n}=={v}\n")
            continue
        # One requirement per package with every published digest, which is the form pip accepts for --require-hashes.
        lines.append(f"{n}=={v} \\\n" + " \\\n".join(f"    --hash=sha256:{h}" for h in hashes[n]) + "\n")
    LOCK.write_text("".join(lines))


def generate() -> None:
    py = closure(direct_python())
    py.pop("tracex", None)
    write_lock(py, {n: file_hashes(n, v) for n, v in sorted(py.items())})
    data = {
        "format": 1,
        "python": {n: {"version": v, "license": py_licence(n)} for n, v in sorted(py.items())},
        "npm": npm_packages(),
        "tools": ci_tool_pins(),
        "tool_licences": json.loads(POLICY.read_text())["tools"],
        "runtimes": {"python": "3.12", "node": "22"},
    }
    MANIFEST.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def allowed(licence: str, policy: dict) -> bool:
    toks = [t.strip() for t in re.split(r"[;/]|\bOR\b|\bAND\b|[()]", licence) if t.strip()]
    return bool(toks) and all(any(a.lower() in t.lower() for a in policy["allowed_markers"]) for t in toks)


def read_lock() -> dict[str, str]:
    """The pins in backend/requirements.lock, whether or not they carry hashes."""
    pins: dict[str, str] = {}
    for line in LOCK.read_text().splitlines():
        head = line.split("--hash")[0].strip().rstrip("\\").strip()
        if head and "==" in head:
            name, version = head.split("==", 1)
            pins[name.strip()] = version.strip()
    return pins


def lock_hash_errors() -> list[str]:
    """Every pin in the lock carries at least one sha256, which is what --require-hashes installs need."""
    problems: list[str] = []
    current: str | None = None
    hashes = 0
    for line in LOCK.read_text().splitlines():
        if "--hash=sha256:" in line:
            if current is None:
                problems.append("a hash line appears before any requirement")
            hashes += 1
        elif "==" in line:
            if current is not None and hashes == 0:
                problems.append(f"{current} has no hash")
            current = line.split("==")[0].strip()
            hashes = 0
    if current is not None and hashes == 0:
        problems.append(f"{current} has no hash")
    return problems


def check() -> list[str]:
    errors: list[str] = []
    data = json.loads(MANIFEST.read_text())
    policy = json.loads(POLICY.read_text())
    lock = read_lock()
    if {n: v["version"] for n, v in data["python"].items()} != lock:
        errors.append("manifest python versions differ from backend/requirements.lock")
    errors += lock_hash_errors()
    npm = npm_packages()
    if {n: v["version"] for n, v in data["npm"].items()} != {n: v["version"] for n, v in npm.items()}:
        errors.append("manifest npm versions differ from frontend/package-lock.json")
    if data["tools"] != ci_tool_pins():
        errors.append("manifest tool pins differ from catalog/tools and .github/workflows/ci.yml")
    if data.get("tool_licences") != policy["tools"]:
        errors.append("manifest tool licences differ from configs/licence-policy.json")
    errors += [f"tool {t} has no recorded licence" for t in data["tools"] if t not in policy["tools"]]
    for tool_file in sorted((ROOT / "catalog" / "tools").glob("*.json")):
        tool = json.loads(tool_file.read_text())
        if tool["id"] not in policy["tools"]:
            errors.append(f"tool definition {tool['id']} has no recorded licence in configs/licence-policy.json")
        if tool["id"] in data["tools"] and tool["version"] != data["tools"][tool["id"]]:
            errors.append(f"tool definition {tool['id']} version {tool['version']} differs from the CI pin {data['tools'][tool['id']]}")
    snapshot = ROOT / "scripts" / "advisory_snapshot.py"
    spec = importlib.util.spec_from_file_location("advisory_snapshot", snapshot)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    errors += mod.verify()
    if "advisory_snapshots" not in policy or "osv-npm" not in policy["advisory_snapshots"]:
        errors.append("advisory snapshot has no recorded licence in configs/licence-policy.json")
    reviewed = policy["reviewed_exceptions"]
    for eco in ("python", "npm"):
        for name, info in data[eco].items():
            if not allowed(info["license"], policy) and f"{eco}:{name}" not in reviewed:
                errors.append(f"{eco}:{name} licence '{info['license']}' is not allowed and has no recorded review")
    for key in reviewed:
        eco, _, name = key.partition(":")
        if name not in data.get(eco, {}):
            errors.append(f"reviewed exception {key} no longer matches a dependency")
    return errors


if __name__ == "__main__":
    if "generate" in sys.argv[1:]:
        generate()
        raise SystemExit(0)
    errs = check()
    for e in errs:
        print(e, file=sys.stderr)
    raise SystemExit(1 if errs else 0)
