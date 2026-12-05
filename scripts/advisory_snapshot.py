"""Pinned offline advisory snapshot for OSV-Scanner (Blueprint 04: 'refreshed by a controlled fetch process and
pinned for offline analysis').

build   NETWORK, run by a person, never by the worker or CI. Downloads the OSV export for the npm ecosystem, keeps every
        GitHub-reviewed advisory (ids starting GHSA-) that is not withdrawn, and writes
        knowledge/advisories/osv-snapshot/ (a deterministic all.zip plus SNAPSHOT.json). The result is reviewed and
        committed like any other change.
verify  Offline. Fails when the committed zip no longer matches the digest and record list in SNAPSHOT.json.

Layout matches what `osv-scanner --offline` reads: <dir>/osv-scalibr/<ecosystem>/all.zip.
Scope (Phase 1, C4 widened from the 80-package list): every reviewed npm advisory in the OSV export, not a curated package list.
Left out on purpose: malware reports (MAL-), advisories GitHub has not reviewed, and withdrawn advisories. See
docs/foundation/dependency-scan.md for what a clean result does and does not mean.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "knowledge" / "advisories" / "osv-snapshot"
META = SNAP_DIR / "SNAPSHOT.json"
ECOSYSTEM = "npm"
ZIP = SNAP_DIR / "osv-scalibr" / ECOSYSTEM / "all.zip"
EXPORT_URL = "https://osv-vulnerabilities.storage.googleapis.com/npm/all.zip"
MAX_EXPORT_BYTES = 600 * 1024 * 1024


def select_records(export: bytes) -> dict[str, bytes]:
    """Reviewed (GHSA-), not withdrawn, with at least one npm package. Serialised the same way for every record."""
    records: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(export)) as z:
        for name in sorted(z.namelist()):
            if not name.startswith("GHSA-") or not name.endswith(".json"):
                continue
            doc = json.loads(z.read(name))
            if doc.get("withdrawn"):
                continue
            if not any(a.get("package", {}).get("ecosystem") == ECOSYSTEM for a in doc.get("affected", [])):
                continue
            records[doc["id"]] = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    return records


def package_names(records: dict[str, bytes]) -> list[str]:
    names: set[str] = set()
    for raw in records.values():
        for a in json.loads(raw).get("affected", []):
            if a.get("package", {}).get("ecosystem") == ECOSYSTEM:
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


def build() -> None:
    req = urllib.request.Request(EXPORT_URL, headers={"User-Agent": "tracex-advisory-snapshot"})
    with urllib.request.urlopen(req, timeout=300) as r:
        export_modified = r.headers.get("Last-Modified", "")
        export = r.read(MAX_EXPORT_BYTES + 1)
    if len(export) > MAX_EXPORT_BYTES:
        raise SystemExit("OSV export is larger than the cap; review the cap before raising it")
    records = select_records(export)
    packages = package_names(records)
    data = build_zip(records)
    ZIP.parent.mkdir(parents=True, exist_ok=True)
    ZIP.write_bytes(data)
    modified = max(json.loads(v)["modified"] for v in records.values())
    META.write_text(json.dumps({
        "format": 2, "ecosystem": ECOSYSTEM, "scope": "all GitHub-reviewed (GHSA-) npm advisories in the OSV export, withdrawn excluded",
        "package_count": len(packages), "packages_sha256": hashlib.sha256("\n".join(packages).encode()).hexdigest(),
        "source": EXPORT_URL, "export_last_modified": export_modified,
        "licence": "CC-BY-4.0 (GitHub Advisory Database records); see configs/licence-policy.json",
        "latest_record_modified": modified, "record_count": len(records), "records": sorted(records),
        "zip_path": str(ZIP.relative_to(SNAP_DIR)), "zip_sha256": hashlib.sha256(data).hexdigest(),
        "version": "npm-" + modified[:10],
    }, indent=2, sort_keys=True) + "\n")


def verify() -> list[str]:
    errors: list[str] = []
    meta = json.loads(META.read_text())
    data = ZIP.read_bytes()
    if hashlib.sha256(data).hexdigest() != meta["zip_sha256"]:
        errors.append("advisory snapshot zip digest differs from SNAPSHOT.json")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n[:-5] for n in z.namelist())
    if names != meta["records"]:
        errors.append("advisory snapshot records differ from SNAPSHOT.json")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        packages = package_names({n: z.read(n) for n in z.namelist()})
    if len(packages) != meta["package_count"] or hashlib.sha256("\n".join(packages).encode()).hexdigest() != meta["packages_sha256"]:
        errors.append("advisory snapshot package list differs from SNAPSHOT.json")
    return errors


if __name__ == "__main__":
    if "build" in sys.argv[1:]:
        build()
        raise SystemExit(0)
    errs = verify()
    for e in errs:
        print(e, file=sys.stderr)
    raise SystemExit(1 if errs else 0)
