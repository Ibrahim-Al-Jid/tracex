"""The OWASP Benchmark for Python: one scan of the corpus, scored against the benchmark's own expected results.

The benchmark ships 1,230 test cases and a CSV that says, for each one, whether it is a real vulnerability and which CWE
it belongs to. This runner scans the corpus once through the real pipeline and scores the run the way the benchmark
defines it: a case that is really vulnerable and reported is a true positive, one that is really vulnerable and not
reported is a false negative, a case that is not vulnerable and reported is a false positive, and one that is not
vulnerable and not reported is a true negative. The score is TPR minus FPR.

Like the near-miss corpus, this is a report and never a gate on quality: a low score is not a failure. The run fails only
when a number differs from the committed baseline, because that is a change nobody has read yet.

The corpus is not vendored. It is GPL-3.0 and it carries deliberately vulnerable code, so CI downloads the pinned archive
and checks its SHA-256 before extracting it, exactly the way the analyzer binaries are pinned:

    cd backend
    python scripts/corpus_owasp_python.py --archive /tmp/benchmarkpython.tar.gz --write
    python scripts/corpus_owasp_python.py --archive /tmp/benchmarkpython.tar.gz --check
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tarfile
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from tests.conftest import _swap_db, alembic_config, run_attempt  # noqa: E402
from tests.helpers import make_world  # noqa: E402

from tracex.core.limits import repo_root  # noqa: E402
from tracex.engine.run import process_job  # noqa: E402
from tracex.infrastructure.jobs import leases  # noqa: E402
from tracex.infrastructure.storage.objects import LocalObjectStore  # noqa: E402

BASELINE = "docs/records/corpus/owasp-python-baseline.json"
PINNED_COMMIT = "f1291485808b66e20ddb6b01b10dc71b3df8c8ba"
PINNED_SHA256 = "0defda4cce2ea7675fbeae5b059b4d7cca7d49232529367133feb1adfb529096"


@contextmanager
def admin_database():
    """An admin database URL: the one CI provides, or an embedded server the way the test suite starts one."""
    external = os.environ.get("TRACEX_TEST_DATABASE_URL")
    if external:
        yield external
        return
    import pgserver

    server = pgserver.get_server(Path(tempfile.mkdtemp(prefix="tracex-owasp-pg-")), cleanup_mode="delete")
    try:
        yield server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
    finally:
        server.cleanup()


@contextmanager
def fresh_database(admin_url: str):
    name = "tx_" + uuid.uuid4().hex[:12]
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield _swap_db(admin_url, name)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def extract_corpus(archive: Path, workdir: Path) -> tuple[Path, Path]:
    """The corpus's testcode directory and its expected-results CSV, from the pinned archive."""
    with tarfile.open(archive) as tar:
        members = [m for m in tar.getmembers() if m.name.endswith(("expectedresults-0.1.csv",)) or "/testcode/" in m.name]
        if not members:
            raise SystemExit(f"{archive} holds no testcode/ and no expected results: is it the benchmark archive?")
        tar.extractall(workdir, members=members, filter="data")
    roots = [p for p in workdir.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise SystemExit(f"expected one top-level directory in the archive, found {len(roots)}")
    root = roots[0]
    csv_path = next(root.glob("expectedresults-*.csv"))
    return root / "testcode", csv_path


def expected_results(csv_path: Path) -> dict[str, dict]:
    """The benchmark's own verdict for each case: is it really vulnerable, and which CWE is it filed under."""
    out: dict[str, dict] = {}
    with csv_path.open(newline="", encoding="utf-8") as fh:
        rows = [line for line in fh if not line.lstrip().startswith("#")]
    for row in csv.DictReader(io.StringIO("".join(rows)), fieldnames=["name", "category", "real", "cwe"]):
        if not row["name"]:
            continue
        out[row["name"].strip()] = {"category": row["category"].strip(),
                                    "real": row["real"].strip().lower() == "true",
                                    "cwe": row["cwe"].strip()}
    return out


def scan_tree(db_url: str, workdir: Path, tree: Path) -> tuple[str, dict]:
    """One scan of the corpus through the real pipeline, exactly the way the fixture suite runs a tree."""
    command.upgrade(alembic_config(db_url), "head")
    eng = create_engine(db_url)
    w = make_world(eng, with_job=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in sorted(tree.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(tree).as_posix())
    store = LocalObjectStore(workdir / "obj")
    key = f"projects/{w['project_id']}/artifacts/a.zip"
    so = store.put(key, buf.getvalue())
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        job = leases.claim_next(c, "w1", datetime(2026, 1, 1, tzinfo=UTC), 60)
    state = process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        payload = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    eng.dispose()
    return state, payload


def score(expected: dict[str, dict], payload: dict) -> dict:
    """The benchmark's own arithmetic, over the cases this run reported."""
    reported: dict[str, list[str]] = {}
    for finding in payload.get("findings", []):
        path = (finding.get("locator") or {}).get("path") or ""
        name = Path(path).stem
        reported.setdefault(name, []).append(finding.get("weakness_id", ""))
    tp = sorted(n for n, e in expected.items() if e["real"] and n in reported)
    fn = sorted(n for n, e in expected.items() if e["real"] and n not in reported)
    fp = sorted(n for n, e in expected.items() if not e["real"] and n in reported)
    tn = sorted(n for n, e in expected.items() if not e["real"] and n not in reported)
    tpr = round(len(tp) / (len(tp) + len(fn)), 4) if (tp or fn) else 0.0
    fpr = round(len(fp) / (len(fp) + len(tn)), 4) if (fp or tn) else 0.0
    by_category: dict[str, dict[str, int]] = {}
    for name, e in expected.items():
        row = by_category.setdefault(e["category"], {"cases": 0, "real": 0, "reported": 0})
        row["cases"] += 1
        row["real"] += 1 if e["real"] else 0
        row["reported"] += 1 if name in reported else 0
    return {
        "cases": len(expected),
        "reported_cases": len(reported),
        "true_positive": len(tp),
        "false_negative": len(fn),
        "false_positive": len(fp),
        "true_negative": len(tn),
        "true_positive_rate": tpr,
        "false_positive_rate": fpr,
        "score": round(tpr - fpr, 4),
        "by_category": by_category,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write the baseline from this run")
    group.add_argument("--check", action="store_true", help="fail when a number differs from the baseline")
    parser.add_argument("--archive", type=Path, required=True, help="the pinned BenchmarkPython tarball")
    args = parser.parse_args(argv)

    repo = repo_root()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        tree, csv_path = extract_corpus(args.archive, work)
        expected = expected_results(csv_path)
        with admin_database() as admin, fresh_database(admin) as url:
            state, payload = scan_tree(url, work, tree)
        numbers = score(expected, payload)
        numbers["state"] = state
        numbers["corpus_commit"] = PINNED_COMMIT
        numbers["corpus_sha256"] = PINNED_SHA256

    path = repo / BASELINE
    if args.write:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(numbers, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {BASELINE}: score {numbers['score']} over {numbers['cases']} cases "
              f"(TPR {numbers['true_positive_rate']}, FPR {numbers['false_positive_rate']}, state {state})")
        return 0

    if not path.is_file():
        # The first run has nothing to compare against, so it reports the numbers and passes. The baseline is written
        # from those numbers and committed, and from then on the job fails only when one of them moves.
        print(f"{BASELINE} does not exist yet: this run is the measurement it will hold", file=sys.stderr)
        print(json.dumps(numbers, indent=2, sort_keys=True))
        return 0
    before = json.loads(path.read_text(encoding="utf-8"))
    keys = ("cases", "reported_cases", "true_positive", "false_negative", "false_positive", "true_negative",
            "true_positive_rate", "false_positive_rate", "score", "state", "by_category")
    moved = [f"{k}: was {before.get(k)}, now {numbers[k]}" for k in keys if before.get(k) != numbers[k]]
    print(f"owasp benchmark python: score {numbers['score']}, TPR {numbers['true_positive_rate']}, "
          f"FPR {numbers['false_positive_rate']} over {numbers['cases']} cases")
    if moved:
        print("a number moved:", file=sys.stderr)
        for line in moved:
            print("  " + line, file=sys.stderr)
        # The whole measurement goes to the log, so the baseline can be rewritten from the run that moved it.
        print(json.dumps(numbers, indent=2, sort_keys=True))
        return 1
    print("every number matches the baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
