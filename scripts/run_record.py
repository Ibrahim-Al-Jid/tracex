"""Write and read the record of a two-agent run: one markdown page and one JSON document that have to agree.

E2.2 asks for a run record in both forms, showing both agents executing and carrying the connection, the model, the
cost, the fixture and the exact commit the run was on. The point of asking for both forms is that a reader can check
them against each other: a page that says one thing and a document that says another is a record that cannot be
trusted, and this script is what makes that a failing check rather than a careful reader's bad afternoon.

    python scripts/run_record.py write --report report.json --connection "name" \
        --fixture backend/tests/fixtures/run-record/synthetic-tree --cost-amount 0 --cost-currency USD \
        --out "$PAGE"
    python scripts/run_record.py check "$PAGE"

``$PAGE`` is the page to create under ``docs/records/live-runs/``; the document is written beside it.

``write`` derives the record from the report a run produced and refuses to write one that ``check`` would reject: both
agents have to appear as executed, the connection name and the fixture have to be given, and the commit is read from
the tree unless one is named. ``check`` is the reader: it parses the page, compares every field with the document beside
it, and returns the problems it found.

A record written here is not evidence that a live run happened, and the format says so in the file itself. ``--kind``
defaults to ``synthetic``, a synthetic record can carry no claim, and the page opens with a banner a reader cannot miss.
Only the maintainer's own run, on their own connection, produces a record whose ``kind`` is ``live``; a sample produced
locally verifies the format and nothing else.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: The format this script writes and reads. A record names it so a later change is a new version rather than a
#: reinterpretation of records already committed.
FORMAT = "run-record-1"

#: The two agents E2.2 is about. A record that shows one of them is a record of a partial pipeline, and the reader
#: refuses it rather than letting "both agents executed" be read into a run where one of them did not.
AGENTS = ("AGT-002", "AGT-003")

KINDS = ("synthetic", "live")
STATUSES = ("completed", "partial")

SHA256 = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")

#: The fields the page and the document both carry, in the order the page prints them. Every one is compared, so a
#: disagreement anywhere fails by name.
FIELDS = ("Record version", "Kind", "Run", "Status", "Commit", "Connection", "Model", "Fixture", "Cost", "Agents",
          "Claims")

FIELD_LINE = re.compile(r"^- (?P<name>[A-Za-z ]+): (?P<value>.*)$", re.MULTILINE)

SYNTHETIC_BANNER = (
    "> **Synthetic sample: format only, not evidence of a live run.** This record was produced offline from synthetic "
    "inputs to exercise the format and the reader. Nothing ran against a provider, no connection was used, and no "
    "credential exists for it. A record that claims otherwise is wrong even if every field below is filled in."
)


def digest(path: Path) -> str:
    """The digest of a fixture: one file's bytes, or a directory's sorted relative names and contents.

    The run is tied to what it read, so the record carries the digest rather than only the path: a fixture edited
    after the run leaves the path the same and the digest different, which is the difference a reader needs.
    """
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if not path.is_dir():
        raise ValueError(f"the fixture {path} is neither a file nor a directory")
    rolling = hashlib.sha256()
    for entry in sorted(p for p in path.rglob("*") if p.is_file()):
        rolling.update(entry.relative_to(path).as_posix().encode())
        rolling.update(b"\0")
        rolling.update(hashlib.sha256(entry.read_bytes()).digest())
    return rolling.hexdigest()


def head_commit(root: Path = REPO) -> tuple[str, str]:
    """The full commit of the tree, and its subject, or empty strings when this is not a git checkout."""
    try:
        sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                             timeout=10, check=False)
        subject = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%s"], capture_output=True,
                                 text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "", ""
    return sha.stdout.strip(), subject.stdout.strip()


def from_report(report: dict, *, connection: str, fixture: Path, commit: tuple[str, str], kind: str,
                cost: dict, claims: list[str]) -> dict:
    """The record for a run, derived from the report that run produced and the facts the report cannot carry."""
    agents = []
    for entry in (report.get("coverage") or {}).get("records") or []:
        check_id = str(entry.get("check_id", ""))
        if check_id.startswith("agent:"):
            agents.append({"id": check_id.split(":", 1)[1], "state": str(entry.get("state", "unknown"))})
    model = report.get("model") or {}
    return {
        "record_version": FORMAT,
        "kind": kind,
        "run": {
            "id": str(report.get("run_id", "")),
            "status": "partial" if report.get("partial") else str(report.get("status", "")),
            "finished_at": str(report.get("generated_at", "")),
        },
        "commit": {"sha": commit[0], "subject": commit[1]},
        "connection": {"name": connection},
        "model": {
            "provider": str(model.get("provider", "")),
            "models": [str(m) for m in model.get("models") or []],
            "calls": int(model.get("calls") or 0),
        },
        "fixture": {"path": fixture.as_posix(), "sha256": digest(fixture)},
        "cost": {
            "currency": str(cost.get("currency", "")),
            "amount": str(cost.get("amount", "")),
            "charged_tokens": int(model.get("charged_tokens") or 0),
        },
        "agents": agents,
        "claims": list(claims),
    }


def render(record: dict) -> dict[str, str]:
    """The record's fields as the page prints them. One place, so the page and the comparison cannot drift apart."""
    models = ", ".join(record["model"]["models"]) or "(none)"
    agents = ", ".join(f"{a['id']} {a['state']}" for a in record["agents"]) or "(none)"
    cost = record["cost"]
    commit = record["commit"]
    fixture = record["fixture"]
    return {
        "Record version": record["record_version"],
        "Kind": record["kind"],
        "Run": record["run"]["id"],
        "Status": record["run"]["status"],
        "Commit": f"{commit['sha']} ({commit['subject']})" if commit["subject"] else commit["sha"],
        "Connection": record["connection"]["name"],
        "Model": f"{record['model']['provider']} / {models} / {record['model']['calls']} call(s)",
        "Fixture": f"{fixture['path']} (sha256 {fixture['sha256']})",
        "Cost": f"{cost['amount']} {cost['currency']} ({cost['charged_tokens']} charged tokens)",
        "Agents": agents,
        "Claims": ", ".join(record["claims"]) or "none",
    }


def _object(value: object, label: str, found: list[str]) -> dict:
    """The value as an object, or an empty one with the field named.

    A record written before the format, or by hand, can put a string where the format wants an object: the Dec 6 intake
    record carries a text `commit`. Reading that as an object raises AttributeError, and the reader would answer a
    traceback where its whole job is to name the field. A missing key is left to the field-level check that follows, so
    it is not reported twice.
    """
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    found.append(f"{label}: expected an object, found {type(value).__name__}")
    return {}


def problems(record: dict) -> list[str]:
    """Everything wrong with a record, each named by the field it is about. Empty means the record is well formed."""
    found: list[str] = []
    if record.get("record_version") != FORMAT:
        found.append(f"Record version: expected {FORMAT!r}, found {record.get('record_version')!r}")
    kind = record.get("kind")
    if kind not in KINDS:
        found.append(f"Kind: expected one of {KINDS}, found {kind!r}")

    run = _object(record.get("run"), "Run", found)
    if not str(run.get("id", "")).strip():
        found.append("Run: the run id is missing")
    if run.get("status") not in STATUSES:
        found.append(f"Status: expected one of {STATUSES}, found {run.get('status')!r}")

    commit = _object(record.get("commit"), "Commit", found)
    if not COMMIT.fullmatch(str(commit.get("sha", ""))):
        found.append("Commit: the full 40-character commit sha is missing or malformed")

    connection = _object(record.get("connection"), "Connection", found)
    if not str(connection.get("name", "")).strip():
        found.append("Connection: the connection name is missing")

    model = _object(record.get("model"), "Model", found)
    if not str(model.get("provider", "")).strip():
        found.append("Model: the provider is missing")
    if not [m for m in model.get("models") or [] if str(m).strip()]:
        found.append("Model: no model is named")

    fixture = _object(record.get("fixture"), "Fixture", found)
    if not str(fixture.get("path", "")).strip():
        found.append("Fixture: the fixture path is missing")
    if not SHA256.fullmatch(str(fixture.get("sha256", ""))):
        found.append("Fixture: the fixture digest is missing or malformed")

    cost = _object(record.get("cost"), "Cost", found)
    for key, label in (("currency", "the currency"), ("amount", "the amount")):
        if not str(cost.get(key, "")).strip():
            found.append(f"Cost: {label} is missing")
    if not isinstance(cost.get("charged_tokens"), int):
        found.append("Cost: the charged token count is missing")

    entries = record.get("agents") or []
    if not isinstance(entries, list):
        found.append(f"Agents: expected a list, found {type(entries).__name__}")
        entries = []
    states = {}
    for entry in entries:
        if not isinstance(entry, dict):
            found.append(f"Agents: an entry is {type(entry).__name__}, not an object with an id and a state")
            continue
        states[str(entry.get("id"))] = str(entry.get("state"))
    for agent in AGENTS:
        if agent not in states:
            found.append(f"Agents: {agent} is not in the record at all")
        elif states[agent] != "executed":
            found.append(f"Agents: {agent} is {states[agent]!r}, so both agents did not execute")

    claims = record.get("claims") or []
    if run.get("status") == "partial" and claims:
        found.append(f"Claims: the run is partial, so it can carry no claim, and it carries {claims}")
    if kind == "synthetic" and claims:
        found.append(f"Claims: a synthetic sample is not evidence, so it can carry no claim, and it carries {claims}")
    return found


def render_markdown(record: dict, *, title: str) -> str:
    """The page: the banner a synthetic sample has to wear, then the fields, then what the record does not say."""
    fields = render(record)
    lines = [f"# Run record: {title}", ""]
    if record["kind"] == "synthetic":
        lines += [SYNTHETIC_BANNER, ""]
    lines += [f"- {name}: {fields[name]}" for name in FIELDS]
    lines += [
        "",
        "## What this record is",
        "",
        (
            "One run of the two specialists the pipeline plans on the same review, recorded so that the connection, "
            "the model, the cost, the fixture and the commit can be read together. `scripts/run_record.py check` "
            "parses these fields and compares them with the JSON document beside this page; a page and a document "
            "that disagree fail that check by field name."
        ),
        "",
    ]
    if record["kind"] == "synthetic":
        lines += [
            (
                "This page is a synthetic sample. It exercises the format and the reader offline, from inputs that "
                "never left the machine. It is not evidence that a live run happened and it must not be cited as one."
            ),
            "",
        ]
    else:
        lines += [
            (
                "This page records a live run made by the maintainer's team on their own connection. It is evidence "
                "of that run and of nothing else: not of a second provider, not of a repeat, and not of a deployment."
            ),
            "",
        ]
    lines += [
        "## What this record does not say",
        "",
        "- It says nothing about a provider or a model that is not named above.",
        (
            "- It says nothing about a run that failed, was retried, or stopped early: those are separate runs with "
            "separate records."
        ),
        "- It carries no key, no token and no connection secret. The connection is named, never described.",
        "",
    ]
    return "\n".join(lines)


def write_record(record: dict, out: Path, *, title: str) -> tuple[Path, list[str]]:
    """Write the page and the document beside it, then read them back. Returns the page and the problems found."""
    found = problems(record)
    if found:
        raise ValueError("the record is not well formed:\n  " + "\n  ".join(found))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(record, title=title), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out, check(out)


def _commit_exists(sha: str) -> bool:
    """Whether this repository holds that commit. Asked only when the caller asks for objects to be verified."""
    done = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True, text=True)
    return done.returncode == 0


def _repo_path(recorded: str) -> Path:
    """A recorded path, resolved from the repository root rather than from wherever the reader was run.

    A record names its fixture relative to the tree (``backend/tests/fixtures/...``), and the reader is run from the
    repository root in CI and from ``backend/`` by anyone following the test instructions. Resolving against the working
    directory would make the same record answer differently in those two places.
    """
    path = Path(recorded)
    if path.is_absolute():
        return path
    done = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    root = Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else Path.cwd()
    return root / path


def check(page: Path, *, verify_objects: bool = False) -> list[str]:
    """The reader: parse the page, compare every field with the document beside it, then judge the record."""
    document = page.with_suffix(".json")
    if not page.is_file():
        return [f"{page}: the page is missing"]
    if not document.is_file():
        return [f"{document}: the JSON document beside the page is missing"]
    try:
        record = json.loads(document.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"{document}: not JSON ({error})"]
    found = problems(record)
    if found:
        # A document that is not well formed cannot be rendered: naming the fields it is missing is the answer, and
        # calling render() on it raises on the first absent key, which answers a traceback instead of the field. Two
        # records in this folder predate the format and fail this way - one has no `agents`, the other a text `commit` -
        # and they are kept as they were written, so the reader has to name what they lack.
        return found
    printed = {m.group("name"): m.group("value").strip() for m in FIELD_LINE.finditer(page.read_text(encoding="utf-8"))}
    expected = render(record)
    for name in FIELDS:
        if name not in printed:
            found.append(f"{name}: the page does not carry this field")
        elif printed[name] != expected[name]:
            found.append(f"{name}: the page says {printed[name]!r} and the document says {expected[name]!r}")
    extra = sorted(set(printed) - set(FIELDS))
    if extra:
        found.append(f"the page carries fields the format does not define: {', '.join(extra)}")
    if verify_objects:
        # The record says which commit it ran on and what its fixture hashed to. Without resolving those two, a record
        # whose commit never existed and whose digest matches no bytes reads as valid. It is opt-in because a shallow
        # clone or a machine without the fixture cannot answer, and a reader that cannot answer must not claim a record
        # is wrong.
        commit = record.get("commit") or {}
        sha = str(commit.get("sha", ""))
        if COMMIT.fullmatch(sha) and not _commit_exists(sha):
            found.append(f"Commit: {sha} is not a commit in this repository")
        fixture = record.get("fixture") or {}
        recorded = str(fixture.get("path", ""))
        if recorded:
            path = _repo_path(recorded)
            if not path.exists():
                found.append(f"Fixture: {recorded} is not in this tree, so its digest cannot be recomputed")
            elif digest(path) != str(fixture.get("sha256", "")):
                found.append(f"Fixture: the recorded digest is not the digest of the bytes at {recorded}")
    return found


def _write(args: argparse.Namespace) -> int:
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    commit = (args.commit, args.commit_subject) if args.commit else head_commit()
    record = from_report(
        report, connection=args.connection, fixture=Path(args.fixture), commit=commit, kind=args.kind,
        cost={"currency": args.cost_currency, "amount": args.cost_amount}, claims=args.claim or [],
    )
    out, found = write_record(record, Path(args.out), title=args.title)
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    print(f"wrote {out} and {out.with_suffix('.json')}")
    return 0


def _check(args: argparse.Namespace) -> int:
    failed = False
    for name in args.pages:
        found = check(Path(name), verify_objects=getattr(args, "verify_objects", False))
        if found:
            failed = True
            print("\n".join(found), file=sys.stderr)
        else:
            print(f"{name}: ok")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write", help="derive a record from a run report and write the pair")
    write.add_argument("--report", required=True)
    write.add_argument("--connection", required=True, help="the connection the run used, by name")
    write.add_argument("--fixture", required=True, help="the tree or file the run scanned")
    write.add_argument("--commit", default="", help="the commit the run was on; default: this tree's HEAD")
    write.add_argument("--commit-subject", default="", help="the commit's subject line, for the page")
    write.add_argument("--kind", choices=KINDS, default="synthetic")
    write.add_argument("--cost-amount", default="0", help="what the run cost, as a decimal string")
    write.add_argument("--cost-currency", default="USD")
    write.add_argument("--claim", action="append", default=[], help="a requirement this run is evidence for")
    write.add_argument("--title", default="two agents on one review")
    write.add_argument("--out", required=True, help="the markdown page to write; the JSON goes beside it")
    write.set_defaults(run=_write)
    check_parser = commands.add_parser("check", help="read a record page and its document")
    check_parser.add_argument("pages", nargs="+")
    check_parser.add_argument("--verify-objects", action="store_true",
                              help="also resolve the recorded commit in this repository and recompute the fixture "
                                   "digest, so a record naming a commit that never existed or a digest that matches no "
                                   "bytes is refused rather than read as valid. Off by default: a shallow clone or a "
                                   "machine without the fixture cannot answer, and an unanswerable check must not "
                                   "claim a record is wrong")
    check_parser.set_defaults(run=_check)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
