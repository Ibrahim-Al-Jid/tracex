"""Fail when a document names a repository path that does not exist.

Fifty-two references in the docs and ADRs name folders that moved, and nothing read them: `docs/foundation/structure.md`
still described a move as in progress after it had landed, because no check compared what a document says with what the
tree holds. This is that check. It is strict: a stale reference fails the job, it is not a warning.

Two kinds of reference are read, and only the ones that make a checkable claim:

* a Markdown link with a relative target (``[text](foundation/known-gaps.md)``), resolved against the file it is in;
* an inline code span that starts at a repository root (``docs/adr/README.md``, ``apps/web``, ``engine/tools``).

A bare ``modules/reviews/pipeline.py`` is relative to the package the document is describing, a route like
``/auth/login`` and a model id like ``openai/gpt-5.4-mini`` are not paths in this repository at all, so none of them is
read: a check that failed on those would be switched off within a week. What is checked is the repository's own layout,
which is the thing that moves.

A path whose first segment is a root is checked whether or not that root still exists, so a document left pointing at a
folder that moved (``apps/web`` after the rename to ``frontend``) fails instead of quietly resolving to nothing.

Three things are read differently, and the run prints how many files each one covered, so nothing is skipped silently:

* ``tests/...`` is the shorthand the docs use for ``backend/tests/...``, and is resolved there. It is not a root, so a
  document that says ``tests/`` is not claiming a folder at the top of the tree.
* The design chapters (``TraceX_Blueprint/``, and ``docs/blueprint/`` after the move) name the layout the product is
  meant to have, not the one it has: what is true of the code lives in ``gaps.md``. Their links are still checked.
* A document that opens with the marker ``<!-- docs-paths: historical -->`` is a record of what happened (a changelog,
  a report of deletions) and its code spans name paths that existed when it was written. Its links are still checked.
* The same marker on a line of its own marks the paragraph under it the same way, and only that paragraph: a living page
  can say which folders it folded without claiming they still exist. Its links are still checked, and the exemption ends
  at the next blank line.

    python scripts/check_docs_paths.py [--root PATH] [file ...]

The default is every Markdown file in the tree, minus the ones a checkout does not have (``node_modules``) and
minus every dot-directory, so a local cache cannot change the count. ``--root``
points the check at another tree, which is how the test proves it fails on a broken path. Exit 0 when every reference
resolves, 1 otherwise. Standard library only, and it reads nothing it checks.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: A reference is checked when its first segment is one of these. The list holds the roots a document may name, not the
#: ones that exist today: `apps` and `frontend` are both here so the rename cannot leave either half stale.
ROOTS = frozenset({
    ".github", "analyzer-runtime", "apps", "backend", "capabilities", "configs", "contracts", "docs", "engine",
    "frontend", "knowledge", "loadtest", "rules", "scripts", "tests", "tool-definitions", "TraceX_Blueprint", "work",
})

#: Where a root-less shorthand in the docs really points. `tests/test_api_flow.py` is `backend/tests/test_api_flow.py`.
PREFIX_ALIASES = {"tests": ("backend/tests",)}

#: The design chapters: a picture of the intended layout, kept apart from what the code is (see docs/gaps.md).
DESIGN_DIRS = ("TraceX_Blueprint", "docs/blueprint")

#: A file that opens with this is a record of what happened, not a claim about the tree.
HISTORICAL_MARKER = "docs-paths: historical"
MARKER_SEARCH_LINES = 40
#: The same marker on a line of its own, marking the paragraph under it rather than the whole document.
PARAGRAPH_MARKER = re.compile(r"^\s*<!--\s*docs-paths:\s*historical\s*-->\s*$")

#: Directories a checkout of this repository never carries, so a document may mention them without one existing.
#: Directories a checkout does not carry, plus every dot-directory: a local cache (.pytest_cache, .ruff_cache) can
#: hold a README.md, and counting it made the document count depend on whether the suite had run in that tree.
NOT_IN_A_CHECKOUT = frozenset({"node_modules", ".venv", "venv", "__pycache__", ".local-objects", ".local-secrets"})

#: A token carrying one of these is a pattern, a placeholder or a template, not a path.
PLACEHOLDER = re.compile(r"[{}<>*?$…]|\.\.\.|\\")

INLINE_CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
LINK_DEFINITION = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", re.MULTILINE)
FENCE = re.compile(r"^\s*(```|~~~)")


class Problem:
    def __init__(self, path: Path, line: int, reference: str, reason: str) -> None:
        self.path, self.line, self.reference, self.reason = path, line, reference, reason

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.reference} ({self.reason})"


def markdown_files(root: Path) -> list[Path]:
    """Every Markdown file in the repository, as git knows it.

    The walk read the filesystem, so a local cache counted: once the suite had run, `.pytest_cache/README.md` was a
    "document" and the count moved without a commit. Enumerating the repository's tracked files is git's own answer, so
    no cache from any tool can move the number, and a fresh checkout and a tree that has just run the suite print the
    same count. Outside a git repository (a test tree, or `--root` at another folder) it falls back to the walk.
    """
    try:
        listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "*.md"],
                                capture_output=True, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError):
        return sorted(p for p in root.rglob("*.md") if not (NOT_IN_A_CHECKOUT & set(p.relative_to(root).parts)))
    return sorted(path for path in (root / name for name in listed.split("\0") if name) if path.is_file())


def prose_lines(text: str) -> list[tuple[int, str]]:
    """Every line that is not inside a fenced code block, with its 1-based number.

    A fenced block holds an example, a command's output or a directory tree, and a tree drawn by hand is a picture of
    the layout rather than a claim about a path in it.
    """
    out: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            out.append((number, line))
    return out


def strip_decorations(token: str) -> str:
    """The path inside a reference: no anchor, no line number, no pytest id, no trailing punctuation."""
    token = token.split("#", 1)[0].split("::", 1)[0]
    if ":" in token:  # backend/src/tracex/api/app.py:112
        head, _, tail = token.rpartition(":")
        if tail.isdigit() or re.fullmatch(r"\d+-\d+", tail):
            token = head
    return token.rstrip(".,;:")


def is_checkable(token: str) -> bool:
    if not token or "://" in token or token.startswith(("/", "#", "~", "mailto:")):
        return False
    if PLACEHOLDER.search(token) or " " in token:
        return False
    if "/" not in token:
        return False
    return token.split("/", 1)[0] in ROOTS


def resolves(root: Path, token: str) -> bool:
    token = token.rstrip("/")
    if not token:
        return False
    if (root / token).exists():
        return True
    head, _, rest = token.partition("/")
    return any((root / alias / rest).exists() for alias in PREFIX_ALIASES.get(head, ()))


def is_design(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    return any(rel == d or rel.startswith(d + "/") for d in DESIGN_DIRS)


def is_historical(text: str) -> bool:
    """A document that opens with the marker is a record of what happened, before any prose of its own.

    The same marker after the document has started talking marks the paragraph under it instead, and only that
    paragraph: a living page is allowed to say which folders it folded without giving up its own code spans.
    """
    for line in text.splitlines()[:MARKER_SEARCH_LINES]:
        if HISTORICAL_MARKER in line:
            return True
        if line.strip() and not line.lstrip().startswith("#"):
            return False
    return False


def check_file(root: Path, path: Path) -> list[Problem]:
    rel = path.relative_to(root)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [Problem(rel, 0, "", f"unreadable: {exc}")]

    problems: list[Problem] = []
    spans_are_claims = not is_design(path, root) and not is_historical(text)
    marked_paragraph = False
    for number, line in prose_lines(text):
        if PARAGRAPH_MARKER.match(line):
            marked_paragraph = True
            continue
        if not line.strip():
            marked_paragraph = False
        # A relative Markdown link is a claim about this tree, so it is always resolved, against this file's folder.
        for target in LINK.findall(line) + LINK_DEFINITION.findall(line):
            cleaned = strip_decorations(target)
            if not cleaned or "://" in cleaned or cleaned.startswith(("#", "/", "mailto:")):
                continue
            if not (path.parent / cleaned).exists():
                problems.append(Problem(rel, number, target, "link target does not exist"))
        if not spans_are_claims or marked_paragraph:
            continue
        for span in INLINE_CODE.findall(line):
            for token in re.split(r"[\s,()\[\]]+", span):
                if is_checkable(token) and not resolves(root, strip_decorations(token)):
                    problems.append(Problem(rel, number, token, "named path does not exist"))
    return problems


def main(argv: list[str]) -> int:
    root = ROOT
    files: list[Path] = []
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root":
            if not args:
                print("FAIL --root needs a directory")
                return 2
            root = Path(args.pop(0)).resolve()
        else:
            files.append(Path(arg))
    if not root.is_dir():
        print(f"FAIL {root} is not a directory")
        return 2
    targets = files or markdown_files(root)
    problems = [p for f in targets for p in check_file(root, f if f.is_absolute() else root / f)]
    for problem in problems:
        print(f"FAIL {problem}")
    def as_path(f: Path) -> Path:
        return f if f.is_absolute() else root / f

    design = sum(1 for f in targets if is_design(as_path(f), root))
    historical = sum(1 for f in targets if not is_design(as_path(f), root)
                     and is_historical(as_path(f).read_text(encoding="utf-8", errors="replace")))
    if problems:
        print(f"{len(problems)} stale reference(s) in {len({p.path for p in problems})} file(s)")
        return 1
    print(f"ok: {len(targets)} document(s), every repository path they name exists "
          f"(code spans not read as claims: {design} design chapter(s), {historical} historical record(s); "
          f"links read in all {len(targets)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
