"""Patch coverage: the lines a change adds are the lines it has to test, and nothing else is measured.

A whole-repo percentage is a number a change can improve by deleting a test somewhere else, and it says nothing about the
code in front of a reviewer. This measures the lines this change added in the source it ships, against the coverage the
test shards recorded, and fails under a floor.

    python scripts/patch_coverage.py --coverage-json coverage.json --base origin/main

Only added lines that the coverage report calls executable are counted: a comment, a blank line or a docstring is not a
line a test can cover. A change that adds no measurable line (a document, a fixture) passes and says so.

A replacement is not an addition. One shape of replacement is exempt: a block with exactly one removed line and exactly
one added line, in a file this gate measures, where both lines carry a real code token in their own file, the new line
carries a real comment token there, and the code before that token is the same on both sides. Then the only thing that
changed is the comment. Everything the diff cannot establish counts.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

#: The share of the added executable lines a change has to cover. High on purpose: a change is where a test is cheapest
#: to write, and the number only has to hold for the lines that change touches.
FLOOR = 90.0

#: What is measured: the code that ships. Tests are how the rest is measured, and a migration's lines run in the
#: migration job, not in a unit test.
MEASURED = ("backend/src/", "scripts/")

#: The only type the coverage tool measures: a licence, a README or a font is not code a test can run.
COVERABLE = (".py",)

#: Where the coverage configuration says what it measures. The roots are read from it rather than restated here, so this
#: gate and the tool that produces its input cannot drift apart.
COVERAGE_CONFIG = "backend/pyproject.toml"

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

#: One entry of a block: its kind, its line number on its own side, and its text without the diff marker.
_Entry = tuple[str, int, int, str]

#: Token types that are structure rather than code. A line carrying only these states nothing a test could run.
_NOT_CODE = frozenset({
    tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
    tokenize.ENCODING, tokenize.ENDMARKER,
})


class Line(NamedTuple):
    """What a line's own tokens say about it."""

    comment: int | None
    code: bool
    spanned: bool


#: A line no token begins or ends on.
NO_TOKENS = Line(None, False, False)


def string_rows(text: str) -> set[int] | None:
    """Every row a string spanning more than one line covers, read from the syntax tree.

    Token spans do not cover every such row. An f-string's interpolation can have an interior row whose only tokens are
    ordinary same-row ones - `{a +` on one row and ` b +` on the next, with the newlines as separate same-row tokens - so
    no single token covers that row, and only the `JoinedStr` node does. The tree is also the same under both interpreters
    this project meets, where the token stream is not: 3.12 splits an f-string into FSTRING_START, FSTRING_MIDDLE and
    FSTRING_END. Only nodes that span more than one line count, because a single-line string does not make its line depend
    on another line, and a file that will not parse returns None so the whole file is refused.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    rows: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            pass
        elif not (isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))):
            continue
        first = getattr(node, "lineno", None)
        last = getattr(node, "end_lineno", None)
        if first is None or last is None or last <= first:
            continue
        rows.update(range(first, last + 1))
    return rows


def line_facts(text: str) -> dict[int, Line] | None:
    """Per line: where a comment token begins on it, whether a code token begins and ends on it, and whether a token
    spanning more than one line covers it.

    The whole file is tokenized rather than one line at a time, because a line has no lexical context of its own: a line
    inside a multi-line string can read exactly like code followed by a comment, and a per-line tokenizer would report a
    comment the file does not have.

    A token that spans lines is not evidence about any of them, and neither is a row of a multi-line string, so every row
    either one covers is marked spanned and is refused later. The rows come from the token spans and from the syntax tree,
    and the tree is what makes the set independent of the interpreter: 3.10 emits one STRING token for a multi-line
    f-string while 3.12 emits FSTRING_START, FSTRING_MIDDLE and FSTRING_END, and an interpolation's interior row can carry
    no spanning token at all on 3.12, but the JoinedStr node covers the same rows on both. A file this cannot read, or
    cannot parse, returns None and every line of it is treated as code.
    """
    facts: dict[int, Line] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            start_row, start_column = token.start
            end_row, _ = token.end
            if start_row != end_row:
                for row in range(start_row, end_row + 1):
                    facts[row] = facts.get(row, NO_TOKENS)._replace(spanned=True)
                continue
            comment, code, spanned = facts.get(start_row, NO_TOKENS)
            if token.type == tokenize.COMMENT:
                comment = start_column
            elif token.type not in _NOT_CODE:
                code = True
            facts[start_row] = Line(comment, code, spanned)
    except Exception:  # noqa: BLE001 - fail closed: an unreadable file has no comment tokens we can trust
        return None
    rows = string_rows(text)
    if rows is None:
        return None
    for row in rows:
        facts[row] = facts.get(row, NO_TOKENS)._replace(spanned=True)
    return facts


def _only_the_comment(
    path: str,
    removed: _Entry,
    added: _Entry,
    read: Callable[[str], tuple[str | None, str | None]] | None,
    cache: dict[str, tuple[dict[int, Line] | None, dict[int, Line] | None]],
) -> bool:
    """Whether a one-for-one replacement changes nothing but a trailing comment.

    Only a type this gate measures is judged at all: a comment token in a file no shard measures is a different language,
    and exempting a line there would change what the gate reports for a file it does not measure.

    The new side must carry a comment token that begins on its own line of its own file: without one there is no comment
    to change and nothing is exempt. Both sides must carry a code token that begins and ends on their own line, because
    otherwise there is no evidence the line is code: a line inside a multi-line string has no token of its own, and its
    text would be accepted as an executable prefix when it is string content. And neither line may be covered by a token
    that spans more than one line, because a row of a multi-line string or f-string is not a statement: on 3.12 an
    f-string's replacement field puts same-line tokens on such a row, which is exactly the row this must not exempt.

    The old side is the whole line when it carries no comment there, and its prefix when it does. The two are compared
    after stripping trailing whitespace, so the whitespace between the last code character and the comment token is not
    compared - in Python that whitespace is interstitial, it belongs to no token and cannot change the syntax tree, so an
    exemption on it cannot let executable code through. Leading whitespace is not stripped, so a line that moved into a
    block is a change.
    """
    if Path(path).suffix not in COVERABLE:
        return False
    if read is None:
        return False
    if path not in cache:
        old_text, new_text = read(path)
        cache[path] = (
            None if old_text is None else line_facts(old_text),
            None if new_text is None else line_facts(new_text),
        )
    old_facts, new_facts = cache[path]
    if old_facts is None or new_facts is None:
        return False
    _, old_no, _, old_line = removed
    _, _, new_no, new_line = added
    old_comment, old_code, old_spanned = old_facts.get(old_no, NO_TOKENS)
    new_comment, new_code, new_spanned = new_facts.get(new_no, NO_TOKENS)
    if old_spanned or new_spanned:
        return False
    if not (old_code and new_code) or new_comment is None:
        return False
    old_code_text = old_line if old_comment is None else old_line[:old_comment]
    return old_code_text.rstrip() == new_line[:new_comment].rstrip()


def added_lines(
    diff: str, read: Callable[[str], tuple[str | None, str | None]] | None = None
) -> dict[str, set[int]]:
    """The line numbers a unified diff adds, per file in the new tree.

    A replacement is not an addition, but only one shape of replacement is exempt: a block with exactly one removed line
    and exactly one added line. A block with more on either side says nothing about which removal corresponds to which
    addition, so its added lines all count. An insertion has nothing removed above it and counts, a pair whose text
    before the comment differs counts, a line that only moved arrives as a removal in one block and an addition in
    another so it counts, and so does every added line of a file that will not tokenize or that the reader cannot supply.
    """
    files: dict[str, set[int]] = {}
    cache: dict[str, tuple[dict[int, Line] | None, dict[int, Line] | None]] = {}
    current: str | None = None
    old_line = new_line = 0
    header = False
    block: list[_Entry] = []

    def flush() -> None:
        nonlocal block
        if current is not None and block:
            removed = [entry for entry in block if entry[0] == "-"]
            added = [entry for entry in block if entry[0] == "+"]
            exempt = len(removed) == 1 and len(added) == 1 and _only_the_comment(
                current, removed[0], added[0], read, cache
            )
            if not exempt:
                for entry in added:
                    files.setdefault(current, set()).add(entry[2])
        block = []

    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            flush()
            header = True
            continue
        if header and raw.startswith("--- "):
            continue  # the old side of a file header, not a removed line
        if raw.startswith("+++ "):
            flush()
            header = False
            path = raw[4:].strip()
            current = None if path == "/dev/null" else path.removeprefix("b/")
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            flush()
            old_line = int(hunk.group(1))
            new_line = int(hunk.group(3))
            continue
        if current is None or not raw:
            continue
        if raw.startswith("+"):
            block.append(("+", 0, new_line, raw[1:]))
            new_line += 1
        elif raw.startswith("-"):
            block.append(("-", old_line, 0, raw[1:]))
            old_line += 1
        elif raw.startswith(" "):
            flush()
            old_line += 1
            new_line += 1
    flush()
    return files


def _git(*args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip() if check else result.stdout


def anchors(base: str, head: str = "HEAD") -> tuple[str, str]:
    """The two commit ids the diff is measured between, resolved once, as full object ids.

    The diff is ``base...HEAD``, which measures from the merge base, so the old side of every file is that commit and the
    new side is HEAD. Both are resolved here, once, and every file read uses those ids: the contents come from two
    commits and never from the working tree, which can be dirty, sparse or checked out at another commit.
    """
    head_sha = _git("rev-parse", head)
    base_sha = _git("merge-base", base, head_sha)
    return base_sha, head_sha


def file_reader(base_sha: str, head_sha: str) -> Callable[[str], tuple[str | None, str | None]]:
    """The two versions of a file, read at the two commits the diff was measured between."""

    def read(path: str) -> tuple[str | None, str | None]:
        return _git("show", f"{base_sha}:{path}", check=False) or None, _git(
            "show", f"{head_sha}:{path}", check=False
        ) or None

    return read


def _relative(path: str, root: str) -> str:
    """A path as the diff names it, from either side: the report may name it absolutely.

    Coverage runs from backend/, so a module it measured says src/...; a file a test imports from outside that tree by
    path - scripts/dependency_audit.py is imported that way - it records absolutely, /home/runner/work/.../scripts/x.py.
    Both are the same file, and a gate that cannot see that reports a covered file as unmeasured.
    """
    cleaned = path.removeprefix("./")
    if cleaned.startswith("/"):
        cleaned = cleaned.removeprefix(root.rstrip("/") + "/")
    return cleaned.removeprefix("backend/")


def measured_roots(config: Path = Path(COVERAGE_CONFIG)) -> tuple[str, ...]:
    """The tree-relative prefixes the coverage report can speak about, from the coverage configuration.

    ``source`` names what ``coverage run`` measures. A directory entry is relative to the configuration's own directory
    (``src/tracex`` in ``backend/pyproject.toml`` is ``backend/src/tracex``); a bare name is a package under that
    directory's ``src``. A file outside every root is one no shard measures - a shell script, a CI tool - and this gate
    says so instead of calling it uncovered. The fallback keeps the script usable on a tree with no configuration.
    """
    try:
        document = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MEASURED
    sources = ((document.get("tool") or {}).get("coverage") or {}).get("run", {}).get("source") or []
    base = config.parent.as_posix().strip(".")
    roots: list[str] = []
    for source in sources if isinstance(sources, list) else [sources]:
        entry = str(source).strip("/")
        if not entry:
            continue
        roots.append(f"{base}/{entry}/" if "/" in entry else f"{base}/src/{entry}/")
    return tuple(roots) or MEASURED


def measured(files: dict[str, set[int]], roots: tuple[str, ...] = MEASURED) -> dict[str, set[int]]:
    return {path: lines for path, lines in files.items() if path.startswith(roots) and lines}


def unmeasured(files: dict[str, set[int]], roots: tuple[str, ...] = MEASURED) -> dict[str, set[int]]:
    """The added files no shard measures: this gate reports them and does not judge them."""
    return {path: lines for path, lines in files.items() if not path.startswith(roots) and lines}


def report(coverage: dict[str, Any], files: dict[str, set[int]], root: str = "") -> tuple[list[str], int, int]:
    """(problems, covered, total) for the added lines that the coverage report knows as executable."""
    known = {_relative(path, root): data for path, data in (coverage.get("files") or {}).items()}
    problems: list[str] = []
    covered = total = 0
    for path, lines in sorted(files.items()):
        data = known.get(_relative(path, root))
        if data is None:
            if Path(path).suffix in COVERABLE:
                problems.append(f"{path}: {len(lines)} added line(s) but the coverage report does not mention the file")
            continue
        executable = set(data.get("executed_lines") or []) | set(data.get("missing_lines") or [])
        counted = lines & executable
        if not counted:
            continue
        hit = counted & set(data.get("executed_lines") or [])
        covered += len(hit)
        total += len(counted)
        if missed := sorted(counted - hit):
            problems.append(f"{path}: {len(missed)} added line(s) never ran: {missed[:10]}")
    return problems, covered, total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail when a change's own lines are not covered.")
    parser.add_argument("--coverage-json", type=Path, required=True)
    parser.add_argument("--base", default="origin/main", help="the commit the change is measured against")
    parser.add_argument("--floor", type=float, default=FLOOR)
    args = parser.parse_args(argv)
    base_sha, head_sha = anchors(args.base)
    print(f"patch coverage: comparing {base_sha}..{head_sha}")
    diff = _git("diff", "--unified=0", f"{base_sha}...{head_sha}")
    root = _git("rev-parse", "--show-toplevel")
    coverage = json.loads(args.coverage_json.read_text(encoding="utf-8"))
    roots = measured_roots()
    added = added_lines(diff, file_reader(base_sha, head_sha))
    for path, lines in sorted(unmeasured(added, roots).items()):
        print(f"::notice title=patch-coverage::{path}: {len(lines)} added line(s) not measured - no coverage root "
              f"covers this file ({', '.join(roots)}), so this gate cannot judge it")
    problems, covered, total = report(coverage, measured(added, roots), root)
    for line in problems:
        print(f"::error title=patch-coverage::{line}")
    if not total:
        print("no added line in the measured source is executable, so there is nothing to cover")
        return 0 if not problems else 1
    share = 100.0 * covered / total
    print(f"patch coverage: {covered}/{total} added lines covered ({share:.1f}%), floor {args.floor:.0f}%")
    if share < args.floor:
        print(f"::error title=patch-coverage::this change covers {share:.1f}% of the lines it adds, under the "
              f"{args.floor:.0f}% floor")
        return 1
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
