"""REQ-027: restore a populated database from a copy, and say what came back.

`scripts/backup_restore_smoke.sh` has run in CI against the migrated schema of an empty database, which proves the
script works and proves nothing about data. This drill fills the gap the requirement names: it builds a database with a
finished review in it - a project, an asset, a scan, its findings, its stored report, its exports and its tool runs -
and the object store beside it, then hands both to the same smoke script, which dumps, restores into a scratch database
and compares every table's row count.

    cd backend
    python scripts/restore_drill.py            # an embedded PostgreSQL server, deleted afterwards
    python scripts/restore_drill.py --keep     # keep the scratch database and print its URL

`TRACEX_TEST_DATABASE_URL` wins over the embedded server, the same way the test suite reads it, so this can run against
a server that already exists. What it does not prove: that the restored rows mean the same thing, which the smoke
script says of itself, and that a restore onto the machine that runs the stack behaves the same way - this runs where
the drill runs.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from corpus_near_miss import admin_database  # noqa: E402
from tests.test_api_flow import env, fixture_zip  # noqa: E402
from tests.test_status_contract import _scan, _work  # noqa: E402

from tracex.core.limits import repo_root  # noqa: E402

#: The tables the requirement is about: a restore that loses a report or a finding is the failure it names, so the drill
#: prints these counts beside the smoke script's all-table comparison.
COUNTED = ("projects", "assets", "artifacts", "artifact_versions", "reviews", "review_runs", "findings",
           "finding_occurrences", "reports", "exports", "tool_runs", "coverage_records")


def _plain(url: str) -> str:
    """The libpq form the smoke script requires, from the SQLAlchemy form the suite uses."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _counts(url: str) -> dict[str, int]:
    import psycopg
    from psycopg import sql

    out: dict[str, int] = {}
    with psycopg.connect(url) as conn:
        for table in COUNTED:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            row = conn.execute(query).fetchone()
            out[table] = int(row[0]) if row else 0
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the scratch database after the drill")
    args = parser.parse_args(argv)

    work = Path(tempfile.mkdtemp(prefix="tracex-restore-drill-"))
    # The suite's object store lives here (`LocalObjectStore(tmp_path / "obj")`), so the drill archives what the review
    # actually wrote: the uploaded archive and the stored report, not an empty directory beside them.
    objects = work / "obj"
    status = 0
    try:
        with admin_database() as admin:
            url = _plain(str(admin))
            os.environ["TRACEX_TEST_DATABASE_URL"] = str(admin)
            built = env.__wrapped__(str(admin), work)  # type: ignore[attr-defined]
            eng, _store, _login = next(built)
            try:
                # A finished review, so the rows under test are the ones a customer would miss.
                env_state = (eng, _store, _login)
                _eng, store, a, ha, pid, sid = _scan(env_state, fixture_zip("positive"), "key-restore-drill")
                _job, run = _work(_eng, store)
                state = run()
                print(f"review: scan {sid} in project {pid} finished {state!r}")
                if state not in ("completed", "partial"):
                    print(f"FAIL: the review finished {state!r}, so there is no report to restore", file=sys.stderr)
                    return 1
                body = a.get(f"/v1/projects/{pid}/scans/{sid}/export", headers=ha).json()
                findings = body["summary"]["total_findings"]
                print(f"review: {findings} findings in the stored report")
                if findings < 1:
                    print("FAIL: the report holds no finding, so the restore would compare empty tables", file=sys.stderr)
                    return 1
                before = _counts(url)
                print("before: " + ", ".join(f"{table} {count}" for table, count in before.items()))
            finally:
                eng.dispose()
                built.close()

            script = repo_root() / "scripts" / "backup_restore_smoke.sh"
            shell = shutil.which("bash") or "/bin/bash"
            # A fixed argv with no shell: the script's path, the database URL and the object store directory.
            result = subprocess.run([shell, str(script), url, str(objects)], text=True,  # noqa: S603
                                    capture_output=True, check=False)
            print(result.stdout.strip())
            if result.stderr.strip():
                print(result.stderr.strip(), file=sys.stderr)
            status = result.returncode
            if status == 0:
                print(f"restore drill: PASS ({len(before)} tables counted, all tables compared by the smoke script)")
            else:
                print(f"restore drill: FAIL (smoke script exited {status})", file=sys.stderr)
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f"kept {work}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
