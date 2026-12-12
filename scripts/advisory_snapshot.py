"""Pinned offline advisory snapshot for OSV-Scanner (Blueprint 04: 'refreshed by a controlled fetch process and
pinned for offline analysis').

build   NETWORK, run by a person, never by the worker or CI. Downloads the OSV export for one ecosystem, keeps every
        reviewed advisory that is not withdrawn, and writes catalog/advisories/osv-snapshot/ (a deterministic all.zip
        plus the ecosystem's manifest). What counts as reviewed is per ecosystem and is listed in SOURCES: GHSA ids
        everywhere, PYSEC on PyPI, GO- for the Go database, RUSTSEC- for RustSec. The result is reviewed and committed
        like any other change.
verify  Offline. Fails when the committed zip no longer matches the digest and record list in SNAPSHOT.json.

Layout matches what `osv-scanner --offline` reads: <dir>/osv-scalibr/<ecosystem>/all.zip.
Scope (Phase 1, C4 widened from the 80-package list): every reviewed npm advisory in the OSV export, not a curated package list.
Left out on purpose: malware reports (MAL-), advisories GitHub has not reviewed, and withdrawn advisories. See
docs/foundation/dependency-scan.md for what a clean result does and does not mean.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "catalog" / "advisories" / "osv-snapshot"
META = SNAP_DIR / "SNAPSHOT.json"
ECOSYSTEM = "npm"
ZIP = SNAP_DIR / "osv-scalibr" / ECOSYSTEM / "all.zip"
MAX_EXPORT_BYTES = 600 * 1024 * 1024

# The OSV export each ecosystem is built from, the manifest that records it, and the id prefixes that are kept. The
# prefix list is per ecosystem because "reviewed" is not the same set everywhere: GHSA ids are GitHub-reviewed, the Go
# vulnerability database's GO- records are curated by the Go team, and RustSec's RUSTSEC- records by the RustSec
# working group. Keeping only GHSA would silently drop most of Go's and Rust's advisories.
SOURCES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "npm": ("SNAPSHOT.json", ("GHSA-",), "Reviewed GHSA advisories, withdrawn excluded"),
    "PyPI": ("SNAPSHOT-PyPI.json", ("GHSA-", "PYSEC-"), "Reviewed GHSA and PYSEC advisories, withdrawn excluded"),
    "Go": ("SNAPSHOT-Go.json", ("GHSA-", "GO-"),
           "Reviewed GHSA advisories and the Go vulnerability database's GO- records, withdrawn excluded"),
    "crates.io": ("SNAPSHOT-crates.io.json", ("GHSA-", "RUSTSEC-"),
                  "Reviewed GHSA advisories and RustSec's RUSTSEC- records, withdrawn excluded"),
    "Maven": ("SNAPSHOT-Maven.json", ("GHSA-",), "Reviewed GHSA advisories, withdrawn excluded"),
}


def select_records(export: bytes, ecosystem: str = ECOSYSTEM) -> dict[str, bytes]:
    """Reviewed, not withdrawn, with at least one package in this ecosystem. Serialised the same way for every record."""
    prefixes = SOURCES[ecosystem][1]
    records: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(export)) as z:
        for name in sorted(z.namelist()):
            if not name.endswith(".json") or not name.startswith(prefixes):
                continue
            doc = json.loads(z.read(name))
            if doc.get("withdrawn"):
                continue
            if not any(a.get("package", {}).get("ecosystem") == ecosystem for a in doc.get("affected", [])):
                continue
            records[doc["id"]] = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    return records


def package_names(records: dict[str, bytes], ecosystem: str = ECOSYSTEM) -> list[str]:
    names: set[str] = set()
    for raw in records.values():
        for a in json.loads(raw).get("affected", []):
            if a.get("package", {}).get("ecosystem") == ecosystem:
                names.add(a["package"]["name"])
    return sorted(names)


def build_zip(records: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(records):
            info = zipfile.ZipInfo(f"{name}.json", date_time=(1980, 1, 1, 0, 0, 0))  # fixed time: reproducible bytes
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, records[name], compresslevel=9)
    return buf.getvalue()


def snapshot_paths(ecosystem: str) -> tuple[Path, Path]:
    meta = SNAP_DIR / SOURCES[ecosystem][0]
    archive = SNAP_DIR / "osv-scalibr" / ecosystem / "all.zip"
    return meta, archive


def build(ecosystem: str) -> None:
    meta, archive = snapshot_paths(ecosystem)
    url = f"https://osv-vulnerabilities.storage.googleapis.com/{ecosystem}/all.zip"
    req = urllib.request.Request(url, headers={"User-Agent": "tracex-advisory-snapshot"})
    with urllib.request.urlopen(req, timeout=300) as r:
        export_modified = r.headers.get("Last-Modified", "")
        export = r.read(MAX_EXPORT_BYTES + 1)
    if len(export) > MAX_EXPORT_BYTES:
        raise SystemExit("OSV export is larger than the cap; review the cap before raising it")
    records = select_records(export, ecosystem)
    if not records:
        raise SystemExit(f"OSV export contained no reviewed {ecosystem} advisories")
    packages = package_names(records, ecosystem)
    data = build_zip(records)
    archive.parent.mkdir(parents=True, exist_ok=True)
    modified = max(json.loads(v)["modified"] for v in records.values())
    manifest = json.dumps({
        "format": 2, "ecosystem": ecosystem,
        "scope": SOURCES[ecosystem][2],
        "package_count": len(packages), "packages_sha256": hashlib.sha256("\n".join(packages).encode()).hexdigest(),
        "source": url, "export_last_modified": export_modified,
        "licence": "CC-BY-4.0; see configs/licence-policy.json and OSV data source attribution",
        "latest_record_modified": modified, "record_count": len(records), "records": sorted(records),
        "zip_path": archive.relative_to(SNAP_DIR).as_posix(), "zip_sha256": hashlib.sha256(data).hexdigest(),
        "version": ecosystem.lower() + "-" + modified[:10],
    }, indent=2, sort_keys=True) + "\n"
    archive.write_bytes(data)
    meta.write_text(manifest, encoding="utf-8", newline="\n")
    print(f"{ecosystem}: {len(records)} advisories, {len(packages)} packages, {len(data)} ZIP bytes")


def verify(ecosystem: str = ECOSYSTEM) -> list[str]:
    errors: list[str] = []
    manifest, archive = snapshot_paths(ecosystem)
    if ecosystem == ECOSYSTEM:
        # The default ecosystem's archive is the module constant, so verification compares the file a caller can see
        # and point elsewhere - the tamper test does exactly that - instead of a second path built from the same parts.
        archive = ZIP
    # A copy of the tree without the committed snapshot used to end in a FileNotFoundError traceback, which says what
    # Python could not open and nothing about what to do. The absence is an answer here, and it names the command that
    # produces the file: a person runs it (it fetches the export), reviews the result and commits it.
    absent = [path for path in (manifest, archive) if not path.exists()]
    if absent:
        message = (f"no advisory snapshot at {absent[0]}; build it with `python scripts/advisory_snapshot.py build` "
                   f"(network, run by a person) and commit the result")
        return [message]
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    data = archive.read_bytes()
    if meta["ecosystem"] != ecosystem or not meta["records"]:
        errors.append("advisory manifest has the wrong ecosystem or no records")
    if hashlib.sha256(data).hexdigest() != meta["zip_sha256"]:
        errors.append("advisory snapshot zip digest differs from SNAPSHOT.json")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n[:-5] for n in z.namelist())
    if names != meta["records"]:
        errors.append("advisory snapshot records differ from SNAPSHOT.json")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        packages = package_names({n: z.read(n) for n in z.namelist()}, ecosystem)
    if len(packages) != meta["package_count"] or hashlib.sha256("\n".join(packages).encode()).hexdigest() != meta["packages_sha256"]:
        errors.append("advisory snapshot package list differs from SNAPSHOT.json")
    return errors


def summary(ecosystem: str = ECOSYSTEM) -> str:
    """One line saying what the verified snapshot holds: the counts, the export date and the archive digest.

    Printed by `verify`, so a refresh record can quote the tool's own answer instead of counting the archive by hand.
    """
    meta, _ = snapshot_paths(ecosystem)
    manifest = json.loads(meta.read_text(encoding="utf-8"))
    return (f"{ecosystem}: {manifest['record_count']} records, {manifest['package_count']} packages, "
            f"export {manifest['export_last_modified']}, newest record {manifest['latest_record_modified']}, "
            f"zip sha256 {manifest['zip_sha256']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("build", "verify"), default="verify")
    parser.add_argument("--ecosystem", action="append", choices=tuple(SOURCES))
    args = parser.parse_args()
    ecosystems = args.ecosystem or tuple(SOURCES)
    failed = False
    for ecosystem in ecosystems:
        if args.action == "build":
            build(ecosystem)
        errors = verify(ecosystem)
        for error in errors:
            print(f"{ecosystem}: {error}", file=sys.stderr)
        failed = failed or bool(errors)
        if not errors:
            print(summary(ecosystem))
    raise SystemExit(int(failed))
