"""The deletion register is a checked artifact (BE-04.03).

`tests/evidence/deletion-register.md` is parsed here, row by row, and the build fails when a row stops being true:

* a row that records a removing commit whose symbol is still in the tree;
* a row still `pending` whose symbol is already gone, which is a removal that landed without recording its commit;
* a plan-drift row whose absent file, or absent literal, has come back;
* a row whose classification, probe, approving side or regression test is missing or outside the vocabulary.

The register exists because a removal and the test that justifies it drift apart silently. This is the same shape as
the `KNOWN_OPEN` check: the artifact is data, the test is the gate.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
REGISTER = BACKEND / "tests" / "evidence" / "deletion-register.md"
SRC = BACKEND / "src"

CLASSIFICATIONS = {"production-dead", "unreachable", "superseded", "plan-drift"}
PROBES = {"definition", "file", "text"}
COMMIT = re.compile(r"^[0-9a-f]{40}$")

#: The one shape an approving cell takes: a decision, named by the side that took it, with its date. A cell that says
#: `not requested` is the other legal value, because a row that removes nothing asks nobody for anything.
APPROVAL = re.compile(r"^Ibrahim's side, \d{1,2} [A-Z][a-z]{2} \d{4}$")

#: Prose that can only be true while the table records no removal. The first group speaks about the register as a
#: whole; the second describes a row that has not been removed yet, so it is only read when no row is still pending.
#: A sentence written for an empty register outlived two removals once, which is why the prose is read at all.
CLAIMS_WHILE_NOTHING_IS_REMOVED = (
    "nothing in this register has been removed yet",
    "nothing has been removed yet",
    "no removal has landed",
    "no row has been removed",
)
CLAIMS_WHILE_A_ROW_IS_PENDING = (
    "still to be met",
    "must be green first",
    "awaits the condition",
)


def _git(*args: str) -> str:
    """A git command's stdout, or an empty string when git cannot answer."""
    try:
        done = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _history_reason() -> str:
    """Why this copy cannot answer a question about history, or "" when it can.

    A shallow clone and a tree with no `.git` at all are the two ways a copy cannot look: both are about how the copy was
    made, not about the register. A full clone answers, and a row that then resolves to nothing is a stale row, which is
    the failure this check exists for - so the skip below is narrow on purpose.
    """
    if not (REPO / ".git").exists():
        return f"this copy has no git history ({REPO} is not a checkout)"
    if _git("rev-parse", "--is-shallow-repository") != "false":
        return "this is a shallow clone, so a removal commit cannot be found"
    return ""


def _removal_commit(row: dict[str, str]) -> str:
    """The commit that removed the row's symbols, found in history rather than typed into the table.

    A deletion-register row is satisfied by a removal commit at the recorded path, or failing that, in the history of
    the file that path resolves to after following renames: the row names where the symbol lived when the row was
    written, and a move before the removal is not evidence either way, so the search follows the file back rather than
    treating the move as the answer.

    Fails closed: a shallow clone, a git that cannot answer, or a search that finds nothing all return an empty
    string, and the caller treats that as a row it cannot resolve. A row is never allowed to pass because the check
    could not look.
    """
    if _git("rev-parse", "--is-shallow-repository") != "false":
        return ""
    symbols = [s.strip().strip("`") for s in row["Symbol"].split(",")]
    found = ""
    for symbol in symbols:
        path = str(_path_of(row).relative_to(REPO))
        found = _git("log", "-1", "--format=%H", f"-S{symbol}", "--", path)
        if not COMMIT.match(found):
            # The row names the module where it lives now, and the removal may predate a move. Follow the file's own
            # renames back through history before calling the row unresolvable: a rename is not evidence of anything.
            found = _git("log", "-1", "--format=%H", "--follow", f"-S{symbol}", "--", path)
        if not COMMIT.match(found):
            return ""
    return found


COLUMNS = ("File and line", "Symbol", "Classification", "Probe", "Reference evidence", "Regression test",
           "Approving side", "Removing commit")


def _rows() -> list[dict[str, str]]:
    """Every data row of the register's table, keyed by column name."""
    lines = [line for line in REGISTER.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    if len(lines) < 3:
        pytest.fail(f"{REGISTER}: the register holds no table rows")
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    assert header[1:] == list(COLUMNS), f"unexpected header: {header}"
    out = []
    for line in lines[2:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == len(header), f"row has {len(cells)} cells, header has {len(header)}: {line[:80]}"
        out.append(dict(zip(header, cells, strict=True)))
    return out


def _defined_names() -> dict[str, list[str]]:
    """Module-level assignment and def names under backend/src, mapped to the file that defines them."""
    names: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for name in re.findall(r"^(?:def |class )?([A-Za-z_][A-Za-z0-9_]*)", text, re.MULTILINE):
            names.setdefault(name, []).append(str(path.relative_to(REPO)))
        for name in re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]+)?=", text, re.MULTILINE):
            names.setdefault(name, []).append(str(path.relative_to(REPO)))
    return names


def _row_targets(row: dict[str, str]) -> list[Path]:
    """The repository paths a row's file cell names.

    A row that records a file names its path in backticks. A plan-drift row names the module the plan called for
    instead, because the file was never written, and a document that points at a path while saying it is absent is
    itself a claim about a path the tree does not have. The module name is resolved here to the two places it would
    live, so the absence is asserted by this test rather than by an exemption in the docs-path check.
    """
    match = re.search(r"`([^`]+)`", row["File and line"])
    assert match, f"row names no path or module: {row['File and line']}"
    first = match.group(1).split(":")[0]
    if "/" in first:
        return [REPO / first]
    parts = first.split(".")
    assert len(parts) > 1, f"row {row['#']}: {first!r} is neither a path nor a dotted module name"
    return [SRC.joinpath(*parts).with_suffix(".py"), SRC.joinpath(*parts, "__init__.py")]


def _path_of(row: dict[str, str]) -> Path:
    """The one repository path a row names, for the probe that reads a file's text and for history."""
    return _row_targets(row)[0]


def _present(row: dict[str, str], defined: dict[str, list[str]]) -> bool:
    """Whether the thing the row records is still in the tree."""
    probe = row["Probe"]
    if probe == "definition":
        symbols = [s.strip().strip("`") for s in row["Symbol"].split(",")]
        return any(symbol in defined for symbol in symbols)
    if probe == "file":
        return any(path.exists() for path in _row_targets(row))
    if probe == "text":
        path = _path_of(row)
        if not path.exists():
            return False
        return row["Symbol"].strip("`") in path.read_text(encoding="utf-8", errors="replace")
    pytest.fail(f"unknown probe {probe!r} in row {row['#']}")


def test_every_row_is_complete_and_in_vocabulary() -> None:
    rows = _rows()
    assert rows, "the register holds no rows"
    for row in rows:
        label = f"row {row['#']}"
        assert row["Classification"] in CLASSIFICATIONS, f"{label}: {row['Classification']!r}"
        assert row["Probe"] in PROBES, f"{label}: probe {row['Probe']!r}"
        for column in ("File and line", "Reference evidence", "Regression test", "Approving side"):
            assert row[column], f"{label}: {column} is empty"


def test_every_approving_cell_is_a_recorded_decision_or_says_none_was_asked_for() -> None:
    """The column records who decided and when, in one shape, or states that nothing was requested.

    It once carried an internal role name and a second date in the same cell, which is not a record of a decision and
    does not belong in an artifact the other side reads. One shape means a reader can tell a decision from prose.
    """
    for row in _rows():
        cell = row["Approving side"]
        assert cell == "not requested" or APPROVAL.match(cell), (
            f"row {row['#']}: approving side {cell!r} is neither 'not requested' nor 'Ibrahim's side, <date>'")


def test_every_regression_test_the_register_names_exists() -> None:
    for row in _rows():
        reference = row["Regression test"].strip("`")
        path_part, _, name = reference.partition("::")
        path = BACKEND / path_part
        assert path.is_file(), f"row {row['#']}: {path_part} does not exist"
        if name:
            assert name in path.read_text(encoding="utf-8"), f"row {row['#']}: {path_part} has no {name}"


def test_no_row_is_stale() -> None:
    """The two failure directions: removed but present, or pending but already gone."""
    defined = _defined_names()
    for row in _rows():
        label = f"row {row['#']} ({row['Symbol']})"
        commit = row["Removing commit"].strip()
        present = _present(row, defined)
        if row["Classification"] == "plan-drift":
            assert commit.startswith("n/a"), f"{label}: a plan-drift row carries a removing commit"
            assert not present, f"{label}: the plan-drift item is back in the tree; the row is stale"
            if row["Probe"] == "file":
                # The row names a module, so the name has to point at a package this tree really has; otherwise the
                # absence would be true of a path nothing could ever have written.
                package = _row_targets(row)[0].parent
                assert package.is_dir(), (f"{label}: {package.relative_to(REPO)} does not exist, so the row names no "
                                          "module this package could hold")
            continue
        if commit == "pending":
            assert present, (f"{label}: marked pending but the symbol is gone; record the removing commit "
                             "and flip the row")
            continue
        if commit == "git:removal":
            assert not present, f"{label}: marked removed in history but the symbol is still in the tree"
            resolved = _removal_commit(row)
            if not resolved:
                reason = _history_reason()
                if reason:
                    pytest.skip(reason)
                pytest.fail(f"{label}: no commit in history removes the symbol")
            continue
            continue
        assert COMMIT.match(commit), f"{label}: removing commit {commit!r} is neither pending, git:removal nor a SHA"
        assert not present, f"{label}: marked removed at {commit} but the symbol is still in the tree"


def _records_a_removal(row: dict[str, str]) -> bool:
    """Whether the row says its symbol is gone: a commit found in history, or one written into the cell."""
    if row["Classification"] == "plan-drift":
        return False
    commit = row["Removing commit"].strip()
    return commit == "git:removal" or bool(COMMIT.match(commit))


def test_the_prose_agrees_with_the_table_about_what_has_been_removed() -> None:
    """The table is the record and the prose around it is written by hand, so the prose is read against the table.

    A paragraph saying nothing had been removed survived the day both removals landed, because the staleness check
    reads rows and no check read sentences. These are the sentences that stop being true at the first removal; a claim
    about a single row's condition is only read once no row is pending, because then it cannot be true of any row.
    """
    rows = _rows()
    removed = [row for row in rows if _records_a_removal(row)]
    if not removed:
        return
    pending = [row for row in rows if row["Removing commit"].strip() == "pending"]
    text = REGISTER.read_text(encoding="utf-8").lower()
    claims = list(CLAIMS_WHILE_NOTHING_IS_REMOVED)
    if not pending:
        claims += list(CLAIMS_WHILE_A_ROW_IS_PENDING)
    contradicted = [claim for claim in claims if claim in text]
    assert not contradicted, (
        f"the register's prose still says {contradicted}, while rows {', '.join(r['#'] for r in removed)} record a "
        f"removal and {len(pending)} row(s) are pending: the prose and the table disagree")


def test_the_register_lives_beside_the_endpoint_matrix() -> None:
    assert REGISTER.is_file()
    assert (REGISTER.parent / "endpoint-family-matrix.md").is_file()
