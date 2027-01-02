"""Seed one account, project, asset and scan for the load-test scenarios (stdlib only: no dependency to install).

    python loadtest/seed.py --base-url http://localhost:8080 --origin http://localhost:8080 \
        --email load@example.test --password 'load-test-password' --data-dir loadtest/.data

It writes the archives the scenarios upload (10 MiB and 50 MiB, stored entries of random bytes so the compressed size
is the size that matters), registers the account if it does not exist, signs in, creates the project and the asset,
uploads the 10 MiB archive and creates one scan. It prints the environment the scenarios read, and with `--env-file`
writes it as shell exports:

    eval "$(python loadtest/seed.py ... --env-file /dev/stdout)"
    k6 run loadtest/poll.js
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

SMALL = 10 * 1024 * 1024
LARGE = 50 * 1024 * 1024
CHUNK = 1024 * 1024


def _request(method: str, url: str, *, headers: dict[str, str], body: bytes | None = None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


# A zip carries headers and a central directory, so the file is a little larger than its contents. The archives are
# built to land under the size asked for, not over it: zip_max_compressed_bytes is a limit on the file.
OVERHEAD = 64 * 1024


def _archive(path: Path, size: int) -> None:
    """A zip whose file size is just under ``size``, made of stored entries so the bytes are the bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and size - OVERHEAD < path.stat().st_size <= size:
        return
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        written = 0
        index = 0
        target = size - OVERHEAD
        while written < target:
            take = min(CHUNK, target - written)
            zf.writestr(f"src/module{index % 50}/file{index}.js", os.urandom(take))
            written += take
            index += 1


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            sha.update(block)
    return sha.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a project, an asset and a scan for the load-test scenarios.")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument(
        "--origin", default="http://localhost:8080", help="the origin the API allows mutations from (TRACEX_ALLOWED_ORIGINS)"
    )
    parser.add_argument("--email", default="loadtest@example.test")
    parser.add_argument("--password", default="load-test-password")
    parser.add_argument("--data-dir", default="loadtest/.data")
    parser.add_argument("--env-file", default=None, help="write the scenario environment here as shell exports")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    data = Path(args.data_dir)
    small, large = data / "archive-10m.zip", data / "archive-50m.zip"
    _archive(small, SMALL)
    _archive(large, LARGE)
    origin = {"Origin": args.origin}
    form = {**origin, "Content-Type": "application/json"}

    status, _, body = _request(
        "POST", f"{base}/auth/register", headers=form, body=json.dumps({"email": args.email, "password": args.password}).encode()
    )
    if status not in (201, 409, 422):
        sys.exit(f"register answered {status}: {body[:200]!r}")

    status, response_headers, body = _request(
        "POST", f"{base}/auth/login", headers=form, body=json.dumps({"email": args.email, "password": args.password}).encode()
    )
    if status != 204:
        sys.exit(f"login answered {status}: {body[:200]!r}")
    cookie_header = response_headers.get("Set-Cookie") or response_headers.get("set-cookie") or ""
    session = cookie_header.split("tx_session=", 1)[1].split(";", 1)[0] if "tx_session=" in cookie_header else ""
    if not session:
        sys.exit("login answered 204 without a session cookie")
    auth = {**origin, "Cookie": f"tx_session={session}"}

    status, _, body = _request("GET", f"{base}/v1/session", headers=auth)
    if status != 200:
        sys.exit(f"session answered {status}: {body[:200]!r}")
    csrf = json.loads(body)["csrf_token"]
    write = {**auth, "Content-Type": "application/json", "X-CSRF-Token": csrf}

    def mutate(method: str, path: str, payload: dict | None, label: str) -> tuple[int, dict]:
        headers = {**write, "Idempotency-Key": f"seed-{label}-{uuid.uuid4()}"}
        body = json.dumps(payload).encode() if payload is not None else None
        code, _, raw = _request(method, f"{base}{path}", headers=headers, body=body)
        return code, (json.loads(raw) if raw else {})

    status, project = mutate("POST", "/v1/projects", {"name": "load-test"}, "project")
    if status != 201:
        sys.exit(f"project answered {status}: {project}")
    project_id = project["id"]

    status, asset = mutate("POST", f"/v1/projects/{project_id}/assets", {"identifier": "loadtest"}, "asset")
    if status != 201:
        sys.exit(f"asset answered {status}: {asset}")
    asset_id = asset["id"]

    digest = _digest(small)
    status, intent = mutate(
        "POST",
        f"/v1/projects/{project_id}/upload-intents",
        {"asset_id": asset_id, "expected_size": small.stat().st_size, "expected_digest": digest},
        "intent",
    )
    if status != 201:
        sys.exit(f"upload intent answered {status}: {intent}")
    upload_url = intent["upload_url"]
    url = upload_url if upload_url.startswith("http") else f"{base}{upload_url}"
    with small.open("rb") as fh:
        # The content PUT is a mutation like any other: it needs the CSRF token and an Idempotency-Key as well as the
        # session, and it is the one route whose body is the payload rather than JSON.
        status, _, raw = _request(
            "PUT",
            url,
            headers={**write, "Content-Type": "application/zip", "Idempotency-Key": f"seed-content-{uuid.uuid4()}"},
            body=fh.read(),
        )
    if status != 204:
        sys.exit(f"upload answered {status}: {raw[:200]!r}")
    status, finalized = mutate("POST", f"/v1/projects/{project_id}/artifacts/finalize", {"intent_id": intent["id"]}, "finalize")
    if status != 201:
        sys.exit(f"finalize answered {status}: {finalized}")

    status, scan = mutate("POST", f"/v1/projects/{project_id}/scans", {"asset_id": asset_id}, "scan")
    if status != 202:
        sys.exit(f"scan answered {status}: {scan}")

    env = {
        "BASE_URL": base,
        "ORIGIN": args.origin,
        "SESSION_COOKIE": session,
        "CSRF_TOKEN": csrf,
        "PROJECT_ID": project_id,
        "ASSET_ID": asset_id,
        "SCAN_ID": scan["scan_id"],
        "ARCHIVE": str(small.resolve()),
        "ARCHIVE_DIGEST": digest,
        "ARCHIVE_50M": str(large.resolve()),
        "ARCHIVE_50M_DIGEST": _digest(large),
    }
    if args.env_file:
        lines = [f"export {key}={shlex.quote(value)}" for key, value in env.items()]
        target = Path(args.env_file)
        # A sourced file is executable shell input and carries a live session cookie.
        with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(lines) + "\n")
    else:
        print(json.dumps(env, indent=2))


if __name__ == "__main__":
    main()
