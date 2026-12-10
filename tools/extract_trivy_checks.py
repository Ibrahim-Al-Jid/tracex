#!/usr/bin/env python3
"""Read every check out of a pinned Trivy binary, and write the register the concept map is checked against.

    python3 tools/extract_trivy_checks.py --binary <pinned-trivy> --out catalog/advisories/trivy-checks/0.77.0.json

The register is the authority for which check ids exist at the pinned version. The concept map names ids and the loader
refuses one the register does not hold, so the register has to be the binary's own answer rather than a list kept by hand.

What it reads, and nothing else:

- the checks embedded in the binary, each a rego source with a leading ``# METADATA`` block, and the rego package that
  follows it;
- the build information the binary carries about itself: the VCS revision, the VCS time and the VCS modified flag;
- the version string, by running the binary once with ``--version``, through subprocess with no shell.

The output is a pure function of the binary: no path, no hostname, no environment, no wall-clock time. ``--date``
records one only when asked, and the committed register does not pass it. The same binary therefore produces the same
bytes, which is what the regeneration test in ``backend/tests/test_trivy_checks.py`` asserts.

``vcs_time`` is the commit timestamp the VCS recorded for the binary's build, with ``vcs_revision`` and
``vcs_modified`` beside it. It is when the commit was made, not proof of when the binary was compiled, and nothing here
reads it as a compile time.

It fails rather than writes a register that is quietly short: no checks found, a version the binary does not report, or
any check id the concept map names but the binary does not carry is an error with a non-zero exit, not a smaller file.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONCEPTS = ROOT / "catalog" / "trivy-concepts.json"
META_MARKER = b"# METADATA\n"
SEARCH_WINDOW = 12000
#: The header keys the generator writes, in its order. ``vcs_time`` is the commit timestamp the VCS recorded at build
#: time, not the moment of compilation; nothing here reads it as a compile time.
HEADER_ORDER = ("tool", "version", "sha256", "size_bytes", "vcs_time", "vcs_revision", "vcs_modified", "goos",
                "goarch", "checks_source", "extracted_at_utc", "count", "count_by_severity", "count_by_category",
                "deprecated_count", "fields")
CHECK_ORDER = ("id", "avd_id", "slug", "title", "severity", "category", "provider", "namespace", "deprecated",
               "input_types")
FIELDS = {
    "id": "the check id trivy reports, e.g. AWS-0107",
    "avd_id": "the AVD alias trivy also carries, e.g. AVD-AWS-0107 (null if the check carries no AVD alias)",
    "slug": "the check's long_id, a readable slug such as aws-ec2-no-public-ingress-sgr",
    "title": "the check title as its metadata carries it",
    "severity": "CRITICAL, HIGH, MEDIUM or LOW",
    "category": "the check's service from its metadata (ec2, s3, compute, iam...), or the scanner family from its "
                "package (kubernetes, dockerfile) where the metadata names no service",
    "provider": "cloud provider from the metadata, null for the non-cloud families",
    "namespace": "the rego package the check lives in",
    "deprecated": "true where the metadata marks the check deprecated (it still ships in this binary)",
    "input_types": "the config types the check selects, e.g. cloud, dockerfile, kubernetes",
}
CHECKS_SOURCE = ("the checks embedded in this binary; the extraction scan ran with --skip-check-update so no OCI checks "
                 "bundle was fetched and nothing was written to a cache")


class ExtractionError(RuntimeError):
    """The binary cannot be read as the register's source, or the register would be quietly short."""


def family(package: str) -> str:
    """The scanner family from a rego package path: ``builtin.dockerfile.DS001`` is ``dockerfile``."""
    parts = package.split(".")
    return parts[1] if len(parts) > 1 else package


def metadata_offsets(data: bytes):
    """Every byte offset at which a ``# METADATA`` block starts."""
    offset = 0
    while True:
        offset = data.find(META_MARKER, offset)
        if offset < 0:
            return
        yield offset
        offset += 1


def parse_block(data: bytes, start: int) -> dict:
    """One metadata block and the rego package that follows it, or an empty mapping when the block is not one."""
    segment = data[start:start + SEARCH_WINDOW].decode("utf-8", "replace")
    lines, package = [], ""
    for line in segment.split("\n")[1:]:
        if line.startswith("#"):
            lines.append(line[2:] if line.startswith("# ") else line[1:])
            continue
        match = re.match(r"\s*package\s+([A-Za-z0-9_.]+)", line)
        if match:
            package = match.group(1)
            break
    try:
        meta = yaml.safe_load("\n".join(lines))
    except yaml.YAMLError:
        return {}
    if not isinstance(meta, dict):
        return {}
    meta["_package"] = package
    return meta


def build_identity(data: bytes) -> dict[str, str | None]:
    """The build settings Go writes into the binary itself."""

    def first(pattern: bytes) -> str | None:
        found = re.search(pattern, data)
        return found.group(1).decode() if found else None

    return {
        "vcs_time": first(rb"build\tvcs\.time=([0-9T:\-]+Z)"),
        "vcs_revision": first(rb"build\tvcs\.revision=([0-9a-f]+)"),
        "vcs_modified": first(rb"build\tvcs\.modified=(true|false)"),
        "goos": first(rb"build\tGOOS=([a-z0-9]+)"),
        "goarch": first(rb"build\tGOARCH=([a-z0-9]+)"),
    }


def binary_version(binary: Path) -> str | None:
    """The version the pinned release reports, asked of the binary itself with no shell in between."""
    try:
        finished = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"Version:\s*(\S+)", finished.stdout or finished.stderr)
    return found.group(1) if found else None


def check_rows(blocks: list[dict]) -> list[dict]:
    """One row per check the blocks carry, sorted by id."""
    rows = []
    for block in blocks:
        custom = block.get("custom")
        if not isinstance(custom, dict) or not custom.get("id") or "title" not in block:
            continue
        aliases = custom.get("aliases") or []
        avd = next((a for a in aliases if isinstance(a, str) and a.startswith("AVD-")), None)
        selector = (custom.get("input") or {}).get("selector") or []
        types = sorted({s.get("type") for s in selector if isinstance(s, dict) and s.get("type")})
        rows.append({
            "id": custom["id"],
            "avd_id": avd,
            "slug": custom.get("long_id"),
            "title": str(block["title"]).strip(),
            "severity": custom.get("severity"),
            "category": custom.get("service") or family(block["_package"]),
            "provider": custom.get("provider"),
            "namespace": block["_package"],
            "deprecated": bool(custom.get("deprecated")),
            "input_types": types,
        })
    rows.sort(key=lambda row: row["id"])
    return rows


def render(document: dict) -> str:
    """The register's bytes. The loader renders the same document the same way, and a test holds the two together."""
    header = document["header"]
    checks = sorted(document["checks"], key=lambda row: row["id"])
    out: dict = {}
    for key in HEADER_ORDER:
        if key == "count":
            out["count"] = len(checks)
        elif key == "count_by_severity":
            out["count_by_severity"] = dict(collections.Counter(r["severity"] for r in checks).most_common())
        elif key == "count_by_category":
            out["count_by_category"] = dict(collections.Counter(r["category"] for r in checks).most_common())
        elif key == "deprecated_count":
            out["deprecated_count"] = sum(1 for r in checks if r["deprecated"])
        elif key in header:
            out[key] = header[key]
    rows = [{key: row[key] for key in CHECK_ORDER if key in row} for row in checks]
    return json.dumps({"header": out, "checks": rows}, indent=1, ensure_ascii=False)


def required_ids(concepts_path: Path = CONCEPTS) -> list[str]:
    """Every check id the concept map names, which the register has to hold."""
    try:
        document = json.loads(concepts_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExtractionError(f"{concepts_path}: cannot read the concept map: {exc}") from exc
    ids = [str(check) for concept in document.get("concepts", []) for check in concept.get("checks", [])]
    return sorted(set(ids))


def document_for(binary: Path, data: bytes, blocks: list[dict], version: str | None, stamp: str | None,
                 concepts_path: Path = CONCEPTS) -> dict:
    """The register's content, or a refusal naming what is missing rather than a file that is quietly short."""
    if not version:
        raise ExtractionError(f"{binary}: the binary did not report a version, so the register would name no source")
    rows = check_rows(blocks)
    if not rows:
        raise ExtractionError(f"{binary}: no checks were found in the binary, so the register would verify nothing")
    missing = [check_id for check_id in required_ids(concepts_path) if check_id not in {r["id"] for r in rows}]
    if missing:
        raise ExtractionError(
            f"{binary}: the concept map names {', '.join(missing)}, which this binary does not carry")
    header = {
        "tool": "trivy",
        "version": version,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
    }
    header.update(build_identity(data))
    header["checks_source"] = CHECKS_SOURCE
    if stamp is not None:
        header["extracted_at_utc"] = stamp
    header["fields"] = dict(FIELDS)
    return {"header": header, "checks": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--binary", required=True, type=Path, help="the pinned trivy binary")
    parser.add_argument("--out", required=True, type=Path, help="the register to write")
    parser.add_argument("--concepts", type=Path, default=CONCEPTS,
                        help="the concept map whose ids the register has to hold")
    parser.add_argument("--date", default=None, help="optional stamp recorded as extracted_at_utc; not for the committed file")
    args = parser.parse_args(argv)
    try:
        data = args.binary.read_bytes()
    except OSError as exc:
        print(f"{args.binary}: cannot be read: {exc}", file=sys.stderr)
        return 1
    blocks = [parse_block(data, start) for start in metadata_offsets(data)]
    try:
        document = document_for(args.binary, data, blocks, binary_version(args.binary), args.date, args.concepts)
    except ExtractionError as exc:
        print(f"refusing to write the register: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(document), encoding="utf-8")
    print(f"{len(document['checks'])} checks written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
