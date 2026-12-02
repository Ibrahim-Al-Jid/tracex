"""Pinned offline advisory snapshot for OSV-Scanner (Blueprint 04: 'refreshed by a controlled fetch process and
pinned for offline analysis').

build   NETWORK, run by a person, never by the worker or CI. Fetches the listed OSV records from api.osv.dev and
        writes knowledge/advisories/osv-snapshot/ (a deterministic all.zip per ecosystem plus SNAPSHOT.json).
        The result is reviewed and committed like any other change.
verify  Offline. Fails when the committed zip no longer matches the digest and record list in SNAPSHOT.json.

Layout matches what `osv-scanner --offline` reads: <dir>/osv-scalibr/<ecosystem>/all.zip.
The snapshot is the GitHub-reviewed advisories (GHSA ids) for a curated package list that matters to Express applications,
not a mirror of the npm advisory database: see docs/foundation/dependency-scan.md.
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


# Packages an Express application is likely to depend on, directly or through common middleware. Widening this list is a
# reviewed change: run `build`, read the diff in SNAPSHOT.json, commit.
SEED_PACKAGES = [
    "express", "body-parser", "cookie", "cookie-parser", "cookie-session", "express-session", "path-to-regexp", "qs", "send",
    "serve-static", "cors", "helmet", "multer", "express-fileupload", "csurf", "morgan", "http-proxy-middleware",
    "jsonwebtoken", "jws", "jose", "passport", "bcrypt", "lodash", "underscore", "minimist", "semver", "ansi-regex", "axios",
    "node-fetch", "follow-redirects", "debug", "ms", "moment", "mongoose", "mongodb", "sequelize", "pg", "mysql", "mysql2",
    "ejs", "pug", "handlebars", "marked", "tar", "glob-parent", "minimatch", "braces", "micromatch", "json5", "yargs-parser",
    "ws", "socket.io", "engine.io", "nodemailer", "dotenv", "validator", "xml2js", "js-yaml", "uuid", "request", "tough-cookie",
    "cross-spawn", "shell-quote", "set-value", "mixin-deep", "y18n", "ini", "nth-check", "postcss", "ajv", "decode-uri-component",
    "serialize-javascript", "fresh", "mime", "negotiator", "ip", "protobufjs", "vm2", "async", "express-validator", "xmldom",
]


def _post(url: str, body: dict) -> dict:  # type: ignore[type-arg]
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
        return json.loads(r.read())  # type: ignore[no-any-return]


def _package_records(name: str) -> dict[str, dict]:  # type: ignore[type-arg]
    out: dict[str, dict] = {}  # type: ignore[type-arg]
    body: dict = {"package": {"name": name, "ecosystem": "npm"}}  # type: ignore[type-arg]
    while True:
        doc = _post("https://api.osv.dev/v1/query", body)
        for v in doc.get("vulns", []):
            if v["id"].startswith("GHSA-"):  # reviewed advisories only; malware reports (MAL-) are not part of this scope
                out[v["id"]] = v
        if not doc.get("next_page_token"):
            return out
        body = {**body, "page_token": doc["next_page_token"]}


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
    for name in SEED_PACKAGES:
        for vid, doc in _package_records(name).items():
            records[vid] = (json.dumps(doc, sort_keys=True, indent=1) + "\n").encode()
    data = build_zip(records)
    ZIP.parent.mkdir(parents=True, exist_ok=True)
    ZIP.write_bytes(data)
    modified = max(json.loads(v)["modified"] for v in records.values())
    META.write_text(json.dumps({
        "format": 1, "ecosystem": ECOSYSTEM, "packages": sorted(SEED_PACKAGES), "source": "https://api.osv.dev/v1/vulns/<id>",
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
