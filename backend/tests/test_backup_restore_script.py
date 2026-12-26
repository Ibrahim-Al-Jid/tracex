"""REQ-027 / NFR-008: the backup and restore script, run against the schema the product migrates.

The CI `docker` job runs the same script against the stack, after a review has been scanned through it, and that is the
record the row cites (`docs/records/2026-12-26-req-027-restore-drill.md`). This is the half a test can hold: the script
is run here, in the suite, against a database with the product's own tables and rows in it, so a change that breaks the
dump, the restore or the comparison fails a test and not a deployment.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from tests.helpers import make_world

from tracex.core.limits import repo_root

SCRIPT = repo_root() / "scripts" / "backup_restore_smoke.sh"


def client_tools() -> Path | None:
    """The directory holding the client tools, or None when only PATH can answer.

    The suite starts its own PostgreSQL through `pgserver`, which ships the matching `pg_dump`, `pg_restore` and `psql`
    beside the server. A CI service container has the server elsewhere, so its clients are taken from PATH instead.
    """
    try:
        import pgserver
    except ImportError:  # pragma: no cover - pgserver is a test dependency
        return None
    candidate = Path(pgserver.__file__).parent / "pginstall" / "bin"
    return candidate if (candidate / "pg_dump").is_file() else None


def libpq_url(sqlalchemy_url: str) -> str:
    """The plain URL the script asks for: it refuses the SQLAlchemy `+psycopg` form by design."""
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)


def test_the_script_restores_every_table_of_a_populated_database(engine, migrated_url: str, tmp_path: Path) -> None:
    make_world(engine, with_artifact_version=True)
    with engine.begin() as conn:
        rows = conn.execute(text("SELECT count(*) FROM projects")).scalar_one()
    assert rows == 1, "the database under test holds the project this test created"

    bin_dir = client_tools()
    env = dict(os.environ)
    if bin_dir is not None:
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    elif shutil.which("pg_dump") is None:
        pytest.skip("no pg_dump, pg_restore or psql on PATH, and pgserver is not installed: the script cannot run here")

    # The object store half: uploads live outside the database, so the script archives a directory and compares counts.
    objects = tmp_path / "objects"
    (objects / "p1").mkdir(parents=True)
    (objects / "p1" / "archive.zip").write_bytes(b"PK\x03\x04not really a zip")
    (objects / "p1" / "report.json").write_text("{}", encoding="utf-8")

    done = subprocess.run(  # noqa: S603 - the script in this repository, with a URL this test built
        ["bash", str(SCRIPT), libpq_url(migrated_url), str(objects)],
        capture_output=True, text=True, timeout=90, env=env, check=False,
    )
    output = f"{done.stdout}\n{done.stderr}"
    assert done.returncode == 0, output

    # Every table was compared, and the tables are the product's own.
    assert "identical row counts" in done.stdout, output
    assert "objects: 2 files archived and listed" in done.stdout, output
    restored = int(done.stdout.split("OK: ", 1)[1].split(" tables", 1)[0])
    assert restored > 40, f"the dump restored {restored} tables, which is not the product's schema: {output}"

    # The scratch database is gone: the script drops it on the way out, also when it fails.
    admin = create_engine(libpq_url(migrated_url), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            leftover = conn.execute(
                text("SELECT count(*) FROM pg_database WHERE datname LIKE 'tracex_restore_%'")
            ).scalar_one()
    finally:
        admin.dispose()
    assert leftover == 0, "the script left its scratch database behind"
