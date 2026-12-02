"""Pinned offline advisory snapshot for OSV-Scanner (Blueprint 04: 'refreshed by a controlled fetch process and
pinned for offline analysis').

build   NETWORK, run by a person, never by the worker or CI. Fetches the listed OSV records from api.osv.dev and
        writes knowledge/advisories/osv-snapshot/ (a deterministic all.zip per ecosystem plus SNAPSHOT.json).
        The result is reviewed and committed like any other change.
verify  Offline. Fails when the committed zip no longer matches the digest and record list in SNAPSHOT.json.

Layout matches what `osv-scanner --offline` reads: <dir>/osv-scalibr/<ecosystem>/all.zip.
This is a small curated seed, not a mirror of the npm advisory database: see docs/foundation/dependency-scan.md.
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
SEED_IDS = [
    "GHSA-35jh-r3h4-6jhm",  # lodash command injection (template)
    "GHSA-vh95-rmgr-6w4m",  # minimist prototype pollution
    "GHSA-xvch-5gv4-984h",  # minimist prototype pollution (2)
    "GHSA-p6mc-m468-83gw",  # lodash prototype pollution
    "GHSA-29mw-wpgm-hmr9",  # lodash ReDoS
    "GHSA-rv95-896h-c2vc",  # express open redirect
    "GHSA-qw6h-vgh9-j6wx",  # express XSS in redirect
    "GHSA-c2qf-rxjj-qqgw",  # semver ReDoS
    "GHSA-93q8-gq69-wqmw",  # ansi-regex ReDoS
    "GHSA-hrpp-h998-j3pp",  # qs prototype pollution
]


def build_zip(records: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(records):
            info = zipfile.ZipInfo(f"{name}.json", date_time=(1980, 1, 1, 0, 0, 0))  # fixed time: reproducible bytes
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, records[name])
    return buf.getvalue()


def build() -> None:
    records: dict[str, bytes] = {}
    for vid in SEED_IDS:
        with urllib.request.urlopen(f"https://api.osv.dev/v1/vulns/{vid}", timeout=30) as r:  # noqa: S310
            doc = json.loads(r.read())
        records[vid] = (json.dumps(doc, sort_keys=True, indent=1) + "\n").encode()
    data = build_zip(records)
    ZIP.parent.mkdir(parents=True, exist_ok=True)
    ZIP.write_bytes(data)
    modified = max(json.loads(v)["modified"] for v in records.values())
    META.write_text(json.dumps({
        "format": 1, "ecosystem": ECOSYSTEM, "source": "https://api.osv.dev/v1/vulns/<id>",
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
    return errors


if __name__ == "__main__":
    if "build" in sys.argv[1:]:
        build()
        raise SystemExit(0)
    errs = verify()
    for e in errs:
        print(e, file=sys.stderr)
    raise SystemExit(1 if errs else 0)
