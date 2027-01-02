"""Fail when a document names a repository path that does not exist.

Fifty-two references in the docs and ADRs name folders that moved, and nothing read them: `docs/foundation/structure.md`
still described a move as in progress after it had landed, because no check compared what a document says with what the
tree holds. This is that check. It is strict: a stale reference fails the job, it is not a warning.

docs-paths: historical — the paths quoted below are examples of stale references, not claims about this tree.

Three kinds of reference are read, and only the ones that make a checkable claim. A source file's comments and
docstrings are read the same way a document's prose is, because a reference to a document that moved is a stale
claim in either: six module headers went on citing a deleted `docs/foundation/phase-boundary.md` through a sweep
that read only Markdown. Only a document path or a folder named as a folder is read there, so a source file name
in a command example is not turned into a claim.

The three:

* a Markdown link with a relative target (``[text](foundation/known-gaps.md)``), resolved against the file it is in;
* an inline code span that starts at a repository root (``docs/adr/README.md``, ``apps/web``, ``catalog/tools``);
* a bare document path in prose, with no backticks around it (``see docs/foundation/docker.md``). A path a reader is
  told to open is a claim whether or not it was marked up as code, and the reference that was wrong when this rule was
  added was exactly that: a page pointing at a document that did not exist, in plain prose, which the first two kinds
  could not see. Only ``.md`` is read this way, so a sentence about a folder or a module is not turned into a claim.

The limit that follows: a reference whose first segment is not one of the repository roots is not read at all, so a
root-less module or folder name (``worker/purge.py``, ``structure.md``) can be stale and pass. That is a deliberate
narrowing, not an oversight: resolving a bare name against the package tree would turn every mention of a standard
module into a claim about this repository. The README states the same limit beside the job.

A third claim is read: a JSON block under a ``### CAP-<id>`` heading inside the ``<!-- record-blocks: current -->``
region is that check's record as it stands, so it is parsed and compared with ``catalog/checks/<id>/check.json``. A block
that omits a field, carries one the record does not, or disagrees on a value fails, named field by field. Blocks outside
the region are the original capability inventory the same page keeps as it was written, so they are not read as claims
about today's records.

A bare ``backend/src/tracex/engine/run.py`` is relative to the package the document is describing, a route like
``/auth/login`` and a model id like ``openai/gpt-5.4-mini`` are not paths in this repository at all, so none of them is
read: a check that failed on those would be switched off within a week. What is checked is the repository's own layout,
which is the thing that moves.

A path whose first segment is a root is checked whether or not that root still exists, so a document left pointing at a
folder that moved (``apps/web`` after the rename to ``frontend``) fails instead of quietly resolving to nothing.

Two things are read differently, and the run prints how many files each one covered, so nothing is skipped silently.
A design chapter is not one of them: its code spans are read like any other page's, because a chapter names the layout
the product is meant to have *and* the files it is built from, and the paths it names are the ones a reader goes looking
for. The exemption it used to have let a deleted test file and a document that never existed sit in chapters unnoticed.
The marker below is the only exemption, and it has to be written on purpose:

* ``tests/...`` is the shorthand the docs use for ``backend/tests/...``, and is resolved there. It is not a root, so a
  document that says ``tests/`` is not claiming a folder at the top of the tree.
* A document that opens with the marker ``<!-- docs-paths: historical -->`` is a record of what happened (a changelog,
  a report of deletions) and its code spans name paths that existed when it was written. Its links are still checked.
* The same marker on a line of its own marks the paragraph under it the same way, and only that paragraph: a living page
  can say which folders it folded without claiming they still exist. Its links are still checked, and the exemption ends
  at the next blank line.

``--strict-references`` is off, and CI does not set it. It carries the reference-level policy and its proof without
changing what the job reads: with it, a record's code spans are read one at a time, and a path that does not resolve
passes only when the history examined proves it was removed. The proof is a pair of reads - the commit that deleted the
path has exactly one parent, the path is present at that parent and absent at that commit, both read with a bounded
object fetch - and nothing wider. A path not found in the history examined fails, because a record naming a path that
existed on no branch is the mistake this check exists for; a shallow checkout proves nothing, so nothing passes on one.
Under the flag a bare file name and a glob are not references, and a path that carries a directory but starts at no
repository root and declares no base is printed as OPEN: named, unclassified, and no verdict either way.

    python scripts/check_docs_paths.py [--root PATH] [--strict-references] [file ...]

The default is every Markdown file in the tree, minus the ones a checkout does not have (``node_modules``) and
minus every dot-directory, so a local cache cannot change the count. ``--root``
points the check at another tree, which is how the test proves it fails on a broken path. Exit 0 when every reference
resolves, 1 otherwise. Standard library only, and it reads nothing it checks.
"""

from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: A reference is checked when its first segment is one of these. The list holds the roots a document may name, not the
#: ones that exist today: `apps` and `frontend` are both here so the rename cannot leave either half stale.
ROOTS = frozenset({
    ".github", "sandbox", "apps", "backend", "capabilities", "configs", "contracts", "docs", "catalog",
    "frontend", "knowledge", "loadtest", "rules", "scripts", "tests", "tool-definitions", "TraceX_Blueprint", "work",
})

#: Where a root-less shorthand in the docs really points. `tests/test_api_flow.py` is `backend/tests/test_api_flow.py`.
PREFIX_ALIASES = {"tests": ("backend/tests",)}


#: A file that opens with this is a record of what happened, not a claim about the tree. It counts only as an HTML
#: comment of its own: the phrase in prose is a page talking about the marker, which is not the same as carrying it.
HISTORICAL_MARKER = "docs-paths: historical"
MARKER_SEARCH_LINES = 40
#: The page-level marker, as a comment line. A document that opens with it is a record; a document that mentions it is not.
MARKER_COMMENT = re.compile(r"^\s*<!--.*?docs-paths:\s*historical\b.*?-->\s*$")
#: The same marker on a line of its own, marking the paragraph under it rather than the whole document.
PARAGRAPH_MARKER = re.compile(r"^\s*<!--\s*docs-paths:\s*historical\s*-->\s*$")
#: Where a record stops being one. A page that grows a section written about this tree says so here, and from that line
#: its code spans are claims again instead of staying hidden behind the exemption at the top.
CURRENT_MARKER = re.compile(r"^\s*<!--\s*docs-paths:\s*current\s*-->\s*$")

#: The current record examples: a block between these markers is the record itself, not a copy kept by hand.
RECORD_REGION = "record-blocks: current"
RECORD_REGION_START = re.compile(r"^\s*<!--\s*record-blocks:\s*current\s*-->\s*$")
RECORD_REGION_END = re.compile(r"^\s*<!--\s*/record-blocks:\s*current\s*-->\s*$")
RECORD_HEADING = re.compile(r"^###\s+(CAP-[A-Za-z0-9.-]+)\s*$")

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
#: A document path written in prose, with no markup: `docs/foundation/docker.md`. Only a `.md` path that starts at a
#: repository root is read, which is the shape a page uses when it tells the reader where to look next.
BARE_DOC = re.compile(r"(?<![\w/.-])((?:docs|backend|frontend|catalog|scripts|configs|contracts|loadtest|sandbox)/[\w./-]+\.md)(?![\w/])")

#: A data file names a document too. Three were already broken and nothing read them: a JSON vocabulary, a rule's YAML
#: header and a Dockerfile each pointed at a document that had moved or never existed, and the Markdown-only sweep could
#: not see any of them. Only a ``docs/...md`` token is read here, and only in a file that is not Markdown, because that is
#: the shape whose whole meaning is "go and read this page": a JSON string, a YAML comment, a Dockerfile comment.
DATA_DOC = re.compile(r"(?<![\w/.-])(docs/[\w./-]+\.md)(?![\w/])")
DATA_SUFFIXES = (".json", ".yml", ".yaml")
DATA_NAMES = ("Dockerfile",)


#: A source file's comments and docstrings name this repository's layout as often as a document does, and a reference to
#: a document that moved is a stale claim either way. Six module headers went on citing a deleted
#: `docs/foundation/phase-boundary.md` through a sweep that read only Markdown, so comments and docstrings are read too.
#: The rule is the same one the code spans use: only a token that starts at a repository root is a claim about the tree,
#: so a package-relative name in a module is not read.
SOURCE_PATH = re.compile(r"(?<![\w/.-])((?:" + "|".join(sorted(ROOTS)) + r")/[\w./-]+)")


#: What the strict mode proved, and what it could not classify. Both are printed, so neither is silent: a proof is a
#: commit id a reader can open, and an OPEN line is a question left for a person rather than a verdict.
PROVED: list[tuple[Path, int, str, str]] = []
SETTLED: list[tuple[Path, int, str, str]] = []
OPEN: list[tuple[Path, int, str, str]] = []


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


def python_files(root: Path) -> list[Path]:
    """Every Python file in the repository, as git knows it, the same way the documents are enumerated."""
    try:
        listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "*.py"],
                                capture_output=True, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError):
        return sorted(p for p in root.rglob("*.py") if not (NOT_IN_A_CHECKOUT & set(p.relative_to(root).parts)))
    return sorted(path for path in (root / name for name in listed.split("\0") if name) if path.is_file())


def source_lines(text: str) -> list[tuple[int, str]]:
    """Every comment and docstring in a Python source, with its 1-based line number.

    A comment is read by the tokenizer, so a `#` inside a string is not one. A docstring is read by the parser, so a
    string that only looks like one is not either. A file the parser cannot read still gives its comments: the check
    is about what the file says, not about whether it compiles, and a syntax error is somebody else's job to fail.
    """
    out: list[tuple[int, str]] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                out.append((token.start[0], token.string))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    try:
        parsed = ast.parse(text)
    except SyntaxError:
        parsed = None
    if parsed is not None:
        for node in ast.walk(parsed):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                        and isinstance(first.value.value, str):
                    out.append((first.lineno, first.value.value))
    return sorted(set(out))


def module_docstring(text: str) -> str:
    """The module's own docstring, or an empty string when it has none or does not parse."""
    try:
        parsed = ast.parse(text)
    except SyntaxError:
        return ""
    body = parsed.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[0].value.value
    return ""


def check_source_file(root: Path, path: Path, *, strict_references: bool = False) -> list[Problem]:
    """A path named in a comment or a docstring, resolved against this tree.

    Not read: a token with a placeholder in it, one inside a URL, and one whose parts name a directory a checkout does
    not carry. Everything else that starts at a root is a claim, and a claim about a document that is not there fails.
    """
    rel = path.relative_to(root)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [Problem(rel, 0, "", f"unreadable: {exc}")]
    record = HISTORICAL_MARKER in module_docstring(text)
    if record and not strict_references:
        return []
    problems: list[Problem] = []
    for start, block in source_lines(text):
        marked = False
        for offset, line in enumerate(block.splitlines()):
            number = start + offset
            if HISTORICAL_MARKER in line:
                marked = True
                continue
            if not line.strip():
                marked = False
                continue
            if marked and not strict_references:
                continue
            for token in SOURCE_PATH.findall(line):
                cleaned = strip_decorations(token)
                if not cleaned:
                    continue
                # A document, or a folder named as a folder, is a claim about this tree's layout. A source file name in a
                # command example, a fixture name or a module id is not: those fail on files that are correct as written,
                # so they are not read. The class this check exists for is the document that moved.
                if not (cleaned.endswith(".md") or token.endswith("/")):
                    continue
                after = line[line.find(token) + len(token):][:1]
                if after in ("<", ">", "{", "}"):
                    continue  # the token stops at a placeholder: a template is not a path
                if "://" in line[max(0, line.find(token) - 8):line.find(token)]:
                    continue  # a URL is not a path in this tree
                if PLACEHOLDER.search(cleaned) or " " in cleaned:
                    continue
                if NOT_IN_A_CHECKOUT & set(Path(cleaned).parts):
                    continue
                if resolves(root, cleaned):
                    continue
                if strict_references and (record or marked):
                    commit, unreadable = removal_proof(root, cleaned.rstrip("/"))
                    if commit:
                        PROVED.append((rel, number, cleaned, commit))
                        continue
                    if unreadable:
                        problems.append(Problem(rel, number, token,
                                                f"the removal evidence could not be read: {unreadable}"))
                        continue
                    problems.append(Problem(rel, number, token,
                                            "named path does not exist (source comment): no removal proof"))
                    continue
                problems.append(Problem(rel, number, token, "named path does not exist (source comment)"))
    return problems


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


def _git(root: Path, *args: str) -> str:
    """Standard output of a git command in this tree, or an empty string when git cannot answer."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    except OSError:
        return ""
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def _git_argv(root: Path, *args: str) -> list[str]:
    """The argument vector every checked read uses.

    Two options are part of the read rather than of the caller. `protocol.allow=never` refuses every transport, so a read
    cannot reach a remote: this clone is partial, and a missing promisor object would otherwise let git fetch it during an
    ordinary read, which would make the proof depend on the network and on an object the local store does not hold.
    `--literal-pathspecs` makes git match the path as written, so a spelling that happens to carry glob or magic
    characters names that literal path and never a pattern.
    """
    return ["git", "-C", str(root), "-c", "protocol.allow=never", "--literal-pathspecs", *args]


def _git_read(root: Path, *args: str) -> tuple[int, str, str]:
    """Status, standard output and standard error of a git command, so a failed read can be told from an empty one."""
    try:
        done = subprocess.run(_git_argv(root, *args), capture_output=True)
    except OSError as exc:
        return 127, "", str(exc)
    return (done.returncode, done.stdout.decode("utf-8", "replace"),
            done.stderr.decode("utf-8", "replace"))


def _git_ok(root: Path, *args: str) -> bool:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True).returncode == 0
    except OSError:
        return False


#: What a checked tree read found. Unreadable is a third outcome and never absence: a read that could not be performed
#: says nothing about whether the path is there.
PRESENT, ABSENT, UNREADABLE = "present", "absent", "unreadable"


def tree_read(root: Path, rev: str, path: str) -> tuple[str, str]:
    """Read one exact path in one commit's tree: (outcome, detail).

    Present is a successful read that returns exactly one entry, and its path is that exact path. Absent is a successful
    read that returns no entry for it. Everything else is unreadable: a non-zero status, an unreadable object or tree, an
    answer for a different path, an answer with no path, or more than one answer. Unreadable is never absence, and it is
    never an approval.
    """
    entry_path = path.rstrip("/")
    status, out, err = _git_read(root, "ls-tree", "-z", rev, "--", entry_path)
    if status != 0:
        return UNREADABLE, f"ls-tree could not read {entry_path} at {rev} (exit {status}: {err.strip() or 'no message'})"
    entries = [entry for entry in out.split("\0") if entry]
    if not entries:
        return ABSENT, ""
    if len(entries) != 1:
        return UNREADABLE, f"ls-tree returned {len(entries)} entries for {entry_path} at {rev}"
    meta, _, name = entries[0].partition("\t")
    fields = meta.split()
    if name != entry_path:
        return UNREADABLE, f"ls-tree answered with {name!r} for {entry_path} at {rev}"
    if len(fields) != 3:
        return UNREADABLE, f"ls-tree returned no object for {entry_path} at {rev}"
    return PRESENT, fields[2]


@lru_cache(maxsize=4096)
def removal_proof(root: Path, path: str) -> tuple[str | None, str | None]:
    """The commit that removed this path, and why the evidence is invalid when it is: (commit, unreadable).

    The proof is three checked reads and nothing wider: the commit that deleted the path has exactly one parent, that
    exact path is present in the parent's tree, and that exact path is absent from the commit's tree. A merge proves
    nothing, because two parents do not say which side a path came from. A read that cannot be performed is not evidence
    of absence: it comes back as unreadable, and the caller fails the reference rather than approving it. A history that
    is not there proves nothing either: a shallow checkout answers no commits for every path.
    """
    status, out, err = _git_read(root, "log", "--all", "--full-history", "--no-renames", "--diff-filter=D",
                                 "--format=%H", "--", path)
    if status != 0:
        return None, f"the history for {path} could not be read (exit {status}: {err.strip() or 'no message'})"
    for commit in out.split():
        status, parents_out, err = _git_read(root, "rev-list", "--parents", "-n", "1", commit)
        if status != 0:
            return None, f"the parents of {commit} could not be read (exit {status}: {err.strip() or 'no message'})"
        parents = parents_out.split()[1:]
        if len(parents) != 1:
            continue
        outcome, detail = tree_read(root, parents[0], path)
        if outcome == UNREADABLE:
            return None, detail
        if outcome != PRESENT:
            continue
        outcome, detail = tree_read(root, commit, path)
        if outcome == UNREADABLE:
            return None, detail
        if outcome == ABSENT:
            return commit, None
    return None, None


@lru_cache(maxsize=4096)
def abbreviation_candidates(root: Path, token: str) -> tuple[str, ...]:
    """The tracked files this reference could be abbreviating: ``docs/adr/033`` is ``docs/adr/033-<slug>.md``.

    One candidate resolves the reference; more than one makes it ambiguous, and an ambiguous reference is left open
    rather than resolved to the first name that happens to sort first.
    """
    return tuple(name for name in _git(root, "ls-files").splitlines()
                 if name.startswith(token) and len(name) > len(token) and name[len(token)] not in "/")


#: Where a build declares what a tool writes. A generated directory is declared by the thing that runs the tool, not
#: inferred from its name, so only these files are read for it.
BUILD_DECLARATIONS = (".github/workflows", "frontend/playwright.config.ts", "frontend/playwright.real.config.ts",
                      "frontend/playwright.docker.config.ts", "frontend/package.json", "package.json", "Makefile")


@lru_cache(maxsize=256)
def declared_tool_output(root: Path, path: str) -> bool:
    """A directory a tool writes, shown three ways and never by name alone: untracked, ignored, and declared by a build.

    All three, because any one of them on its own would pass a path that is simply missing: a path is not a tool output
    because it is ignored, and it is not one because it is untracked. The declaration is what says a tool writes there,
    and it is read from the files that run the tool rather than from prose.
    """
    if _git(root, "ls-files", "--", path).strip():
        return False  # tracked: it is part of the tree, not something a run writes
    if not (_git_ok(root, "check-ignore", "-q", path) or _git_ok(root, "check-ignore", "-q", path + "/")):
        return False  # not ignored: nothing says a tool writes it
    for name in _git(root, "ls-files").splitlines():
        if not name.startswith(BUILD_DECLARATIONS):
            continue
        try:
            if path in (root / name).read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


#: A record can declare what one of its relative references means: one reference, one exact target, one removal commit.
#: The commit is written in full, because a declaration naming an abbreviated id does not name a commit.
DECLARATION = re.compile(
    r"<!--\s*docs-paths:\s*reference\s+(\S+)\s*->\s*(\S+)\s+removed-in\s+([0-9a-f]{40})\s*-->")


def declared_references(text: str) -> dict[str, tuple[str, str]]:
    """The bindings a record declares, keyed by the reference each one is about."""
    return {token: (target, sha) for token, target, sha in DECLARATION.findall(text)}


def reference_occurrences(text: str, token: str) -> int:
    """How many times this record carries the reference, counted the way the check reads references.

    A declaration binds one reference, so a token that occurs twice is two references and one declaration cannot say
    which of them it is about. Counting them is the only way to know, and a declaration that approves an unknown number
    of occurrences would be the page-wide exemption again under a smaller name.
    """
    count = 0
    for _, line in prose_lines(text):
        if DECLARATION.search(line):
            continue
        for span in INLINE_CODE.findall(line):
            for piece in re.split(r"[\s,()\[\]]+", span):
                if strip_decorations(piece) == token:
                    count += 1
    return count


def declaration_problem(root: Path, token: str, target: str, sha: str) -> str | None:
    """Why a declaration does not bind or does not hold, or None when it does.

    It binds one reference to one exact target, so the reference has to be that target's own tail at a path boundary:
    ``foundation/phase-boundary.md`` binds to ``docs/foundation/phase-boundary.md`` and to nothing else. The proof is
    then the one the removal rule already uses, applied to the declared target - present at the removal commit's sole
    parent and absent at the commit - and a target that merely exists in some other historical tree is not that proof.
    """
    if not (target == token or target.endswith("/" + token)):
        return f"the reference is not the tail of {target}, so the declaration binds nothing"
    status, parents_out, err = _git_read(root, "rev-list", "--parents", "-n", "1", sha)
    if status != 0:
        return f"the parents of {sha} could not be read (exit {status}: {err.strip() or 'no message'})"
    parents = parents_out.split()[1:]
    if len(parents) != 1:
        return f"{sha} does not have exactly one parent"
    outcome, detail = tree_read(root, parents[0], target)
    if outcome == UNREADABLE:
        return f"the parent tree could not be read: {detail}"
    if outcome != PRESENT:
        return f"{target} is not present at {parents[0]}, the parent of {sha}"
    outcome, detail = tree_read(root, sha, target)
    if outcome == UNREADABLE:
        return f"the removing commit's tree could not be read: {detail}"
    if outcome != ABSENT:
        return f"{target} is still present at {sha}"
    return None


#: Where a reference the repository cannot verify is approved, one occurrence at a time. The list is read from a trusted
#: revision and never from the tree under review: a change that can extend the list is a change approving itself, which
#: is the page-wide exemption again under a smaller name.
UNVERIFIED_LIST = "docs/records/reviews/unverified-references.json"

#: The five parts of a window, and nothing else. An entry with an extra key, a missing key or an empty part refuses the
#: whole list rather than half of it: a list read partly is a list whose meaning nobody knows.
UNVERIFIED_KEYS = ("record", "reference", "line", "above", "below")

#: The references an approval covered, printed apart from the ones the checker verified, and the reason the list could
#: not be used at all. The three are cleared per run the way PROVED and OPEN are.
APPROVED_UNVERIFIED: list[tuple[Path, int, str, str]] = []
APPROVALS: list[dict[str, str]] = []
APPROVALS_ERROR: str | None = None


def load_approvals(root: Path, rev: str) -> tuple[list[dict[str, str]], str | None]:
    """The approvals at a trusted revision, or why they cannot be read.

    Read with `git show`, so the copy that judges is the copy the base carries. A missing file, unreadable JSON, an
    empty list or an entry that is not exactly the five parts of a window is a refusal, not a partial read.
    """
    shown = _git(root, "show", f"{rev}:{UNVERIFIED_LIST}")
    if not shown.strip():
        return [], f"{UNVERIFIED_LIST} cannot be read at {rev}"
    try:
        data = json.loads(shown)
    except ValueError:
        return [], f"{UNVERIFIED_LIST} at {rev} is not JSON"
    entries = data.get("approved_unverified") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        return [], f"{UNVERIFIED_LIST} at {rev} carries no approved_unverified list"
    loaded: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict) or tuple(sorted(entry)) != tuple(sorted(UNVERIFIED_KEYS)):
            return [], (f"an entry in {UNVERIFIED_LIST} at {rev} does not carry exactly "
                        f"{', '.join(UNVERIFIED_KEYS)}")
        if not all(isinstance(entry[key], str) and entry[key].strip() for key in UNVERIFIED_KEYS):
            return [], f"an entry in {UNVERIFIED_LIST} at {rev} has an empty part"
        loaded.append({key: entry[key] for key in UNVERIFIED_KEYS})
    return loaded, None


def window_positions(text: str, entry: dict[str, str]) -> list[int]:
    """The 1-based line numbers in this record whose window matches the entry exactly.

    A window is the reference line and its nearest nonblank neighbours above and below, matched literally and never by
    line number, so a line that moves inside its own record keeps its approval and a line whose neighbours changed does
    not. The list is what decides: one position approves that occurrence, more than one is ambiguity, none is stale.
    """
    lines = text.splitlines()
    found: list[int] = []
    for index, line in enumerate(lines):
        if line != entry["line"] or entry["reference"] not in line:
            continue
        above = next((lines[i] for i in range(index - 1, -1, -1) if lines[i].strip()), "")
        below = next((lines[i] for i in range(index + 1, len(lines)) if lines[i].strip()), "")
        if above == entry["above"] and below == entry["below"]:
            found.append(index + 1)
    return found


def approval_state(rel: Path, reference: str, text: str, number: int) -> tuple[str, str]:
    """Whether an approval covers this occurrence of this reference, and what to say about it.

    Approved needs one entry for this record and reference whose window matches exactly one line, and that line has to
    be this one. A second occurrence of the same reference inherits nothing: it was never read by the approver, and a
    form that let one window approve every occurrence would be the page-wide exemption under a smaller name.
    """
    if not APPROVALS:
        return "none", ""
    entries = [entry for entry in APPROVALS
               if entry["record"] == rel.as_posix() and entry["reference"] == reference]
    if not entries:
        return "none", ""
    positions = [(entry, window_positions(text, entry)) for entry in entries]
    widest = max(len(found) for _, found in positions)
    if widest > 1:
        return "ambiguous", f"the approval's window matches {widest} places in this record"
    for entry, found in positions:
        if found == [number]:
            return "approved", "approved unverified: the reference line and its two neighbours"
    if all(not found for _, found in positions):
        return "stale", "the approval's window no longer matches this record"
    return "none", ""


#: A note can quote a reference it is about, and the quotation is then text about a reference rather than a reference.
#: The form is the whole line - the original's line number, then its token, byte for byte, and nothing else - so the
#: quotation stands alone and its explanation goes on the line below. The binding is to one occurrence the parser itself
#: reads - an earlier line, that token, that span - and only while the note syntax holds and exactly one quotation names
#: it. A heading, a marker or a copied sentence on its own suppresses nothing, a line carrying anything after the form
#: is not a quotation, a quotation of a quotation binds nothing, and a line inside a fenced block is not an occurrence.
NOTE_HEADING = re.compile(r"^## Note on line ([0-9]+)\b")
QUOTATION_FORM = re.compile(r"^Line ([0-9]+) names `([^`]+)`\.$")


def tokens_in(line: str) -> list[str]:
    """The code-span tokens a line carries, split and stripped the way the reference reading splits them."""
    tokens: list[str] = []
    for span in INLINE_CODE.findall(line):
        for piece in re.split(r"[\s,()\[\]]+", span):
            tokens.append(strip_decorations(piece))
    return tokens


def claim_lines(text: str, spans_are_claims: bool) -> list[tuple[int, str, bool]]:
    """The prose lines the strict loop reads, each with whether its code spans are claims about this tree.

    The loop walks this list, so the marker state machine is applied once and there is one notion of which lines are
    read. A declaration line and a marker line are not yielded: the loop skips them before it reads anything.
    """
    marked_paragraph = False
    lines: list[tuple[int, str, bool]] = []
    for number, line in prose_lines(text):
        if DECLARATION.search(line):
            continue
        if PARAGRAPH_MARKER.match(line):
            marked_paragraph = True
            continue
        if CURRENT_MARKER.match(line):
            # The record says where it stops being one, so the guard resumes here rather than at the end of the page.
            spans_are_claims = True
            marked_paragraph = False
            continue
        if not line.strip():
            marked_paragraph = False
        lines.append((number, line, spans_are_claims and not marked_paragraph))
    return lines


def line_occurrences(line: str, strict_references: bool) -> list[tuple[int, str, str]]:
    """The occurrences the loop reads on one line: (span index, the span as written, one token of it).

    This is the only place a code span is split into tokens, so the quotation binding and the loop cannot disagree about
    what an occurrence is. A span reading `a, b` is two occurrences, and the span text is carried beside each of them
    because a quotation has to match the original's spelling byte for byte rather than a normalised form of it.
    """
    found: list[tuple[int, str, str]] = []
    for span_index, span in enumerate(INLINE_CODE.findall(line)):
        for token in re.split(r"[\s,()\[\]]+", span):
            if "<" in token or ">" in token:
                continue  # a placeholder, not a name
            cleaned = strip_decorations(token)
            if strict_references and (not cleaned or PLACEHOLDER.search(cleaned) or " " in cleaned):
                continue  # a glob, a template or a phrase: a pattern, not a path
            found.append((span_index, span, token))
    return found


def quoted_occurrences(text: str, strict_references: bool = True) -> dict[tuple[int, int, str], tuple[int, int, str]]:
    """The quotations that bind: (quotation line, span index, token) -> (original line, span index, token).

    The form is the whole line - the original's line number, then its token, byte for byte, and nothing else - so a line
    carrying anything after it is not a quotation. Both sides come from the same occurrence record the loop reads, so a
    quotation cannot bind to a token the loop never evaluates. A quotation binds only when the note syntax holds - a
    heading naming that line, a blank line, then the quotation - the original is earlier, carries that spelling as
    exactly one token of exactly one span, is not itself a quotation, and exactly one quotation names it.
    """
    prose = dict(prose_lines(text))
    claims = claim_lines(text, strict_references)
    occurrences: dict[int, list[tuple[int, str, str]]] = {}
    for number, line, is_claim in claims:
        if is_claim:
            occurrences[number] = line_occurrences(line, strict_references)

    candidates: list[tuple[tuple[int, int, str], tuple[int, int, str]]] = []
    for number, line, is_claim in claims:
        if not is_claim:
            continue
        form = QUOTATION_FORM.fullmatch(line)
        if not form:
            continue
        original, spelling = int(form.group(1)), form.group(2)
        if strip_decorations(spelling) != spelling:
            continue  # a decorated spelling is not the original's token byte for byte
        if original >= number:
            continue  # only an earlier line can be quoted
        heading = NOTE_HEADING.match(prose.get(number - 2, ""))
        if not heading or int(heading.group(1)) != original:
            continue  # the note syntax is a heading naming that line, then a blank line, then the quotation
        if prose.get(number - 1, "").strip():
            continue
        found = [occurrence for occurrence in occurrences.get(original, [])
                 if occurrence[1] == spelling and occurrence[2] == spelling]
        if len(found) != 1:
            continue  # the original must carry that spelling as one token of one span, or nothing binds
        occurrence = found[0]
        candidates.append(((number, 0, spelling), (original, occurrence[0], occurrence[2])))

    quotation_keys = {quote for quote, _original in candidates}
    kept = [(quote, original) for quote, original in candidates if original not in quotation_keys]
    counts: dict[tuple[int, int, str], int] = {}
    for _quote, original in kept:
        counts[original] = counts.get(original, 0) + 1
    return {quote: original for quote, original in kept if counts[original] == 1}


def original_disposed(rel: Path, original: tuple[int, int, str]) -> bool:
    """Whether that exact occurrence - this token, on this line - is an approved unverified entry in the trusted list.

    The quote exclusion rests on one authority and only one: a person's approval of that occurrence. A reference the
    history proves removed, a reference an abbreviation or a declared tool output settles, and a path that happens to
    exist on disk are all independent of the approver, and none of them disposes of a quotation. Keyed by the token and
    not by the line, because another token on the same line disposing of this one would let a quotation inherit from
    something the approver never read.
    """
    line, _span, token = original
    return any(rel == r and line == n and token == ref for r, n, ref, *_ in APPROVED_UNVERIFIED)


def _approval_or_problem(rel: Path, number: int, token: str, reference: str, text: str,
                         problems: list[Problem], reason: str) -> None:
    """Record an approval, or the failure the reference would have been without one.

    An entry that no longer binds is a failure and not a quiet fallback: a stale approval is a person's decision that no
    longer applies to anything, and treating it as a pass is how a list stops meaning what it says.
    """
    state, why = approval_state(rel, reference, text, number)
    if state == "approved":
        APPROVED_UNVERIFIED.append((rel, number, reference, why))
        return
    if state in ("ambiguous", "stale"):
        problems.append(Problem(rel, number, token, f"the approval does not bind: {why}"))
        return
    problems.append(Problem(rel, number, token, reason))


def is_historical(text: str) -> bool:
    """A document that opens with the marker is a record of what happened, before any prose of its own.

    The marker counts as an HTML comment line, not as a phrase: a page that explains the marker in its opening sentence
    is a page about the exemption, and treating it as exempt hid its own code spans.

    The same marker after the document has started talking marks the paragraph under it instead, and only that
    paragraph: a living page is allowed to say which folders it folded without giving up its own code spans.
    """
    for line in text.splitlines()[:MARKER_SEARCH_LINES]:
        if MARKER_COMMENT.match(line):
            return True
        if line.strip() and not line.lstrip().startswith("#"):
            return False
    return False


def exemption_closed(text: str) -> bool:
    """A page-level exemption that ends partway: the record says where it stops being one."""
    if not is_historical(text):
        return False
    return any(CURRENT_MARKER.match(line) for _, line in prose_lines(text))


def _walk_records(text: str) -> tuple[list[tuple[int, str, int, str]], list[str]]:
    """The record blocks in the current-record region, and what is wrong with the region itself.

    A block is a ``### CAP-<id>`` heading followed by a fenced block; its body is the fenced text. The region must open,
    close and hold at least one block: an empty or unclosed region is a check that has quietly stopped checking.
    """
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if RECORD_REGION_START.match(line)), None)
    if start is None:
        return [], []
    end = next((i for i, line in enumerate(lines[start + 1:], start + 1) if RECORD_REGION_END.match(line)), None)
    if end is None:
        return [], [f"the {RECORD_REGION} region is never closed"]
    blocks: list[tuple[int, str, int, str]] = []
    index = start + 1
    while index < end:
        heading = RECORD_HEADING.match(lines[index])
        if not heading:
            index += 1
            continue
        fence = index + 1
        while fence < end and not FENCE.match(lines[fence]):
            fence += 1
        if fence >= end:
            blocks.append((index + 1, heading.group(1), 0, ""))
            index += 1
            continue
        close = fence + 1
        while close < end and not FENCE.match(lines[close]):
            close += 1
        blocks.append((index + 1, heading.group(1), fence + 1, "\n".join(lines[fence + 1:close])))
        index = close + 1
    if not blocks:
        return [], [f"the {RECORD_REGION} region holds no record block"]
    return blocks, []


def record_block_count(text: str) -> int:
    """How many record blocks this document puts up to be compared."""
    return len(_walk_records(text)[0])


def record_problems(root: Path, rel: Path, text: str) -> list[Problem]:
    """Every block in the current-record region, compared with the record it shows, field by field.

    The block is a copy of the record for a reader who does not open the folder, so a copy that has drifted is worse
    than no copy: it states a record the registry does not hold, and the page still reads as authoritative.
    """
    blocks, problems = _walk_records(text)
    out = [Problem(rel, 0, RECORD_REGION, reason) for reason in problems]
    for line, check_id, fence_line, body in blocks:
        if not fence_line:
            out.append(Problem(rel, line, check_id, "the heading is not followed by a fenced block"))
            continue
        record_path = root / "catalog" / "checks" / check_id / "check.json"
        if not record_path.is_file():
            out.append(Problem(rel, line, check_id, "no record at catalog/checks/<id>/check.json"))
            continue
        try:
            shown = json.loads(body)
        except ValueError as exc:
            out.append(Problem(rel, fence_line, check_id, f"the block is not JSON: {exc}"))
            continue
        if not isinstance(shown, dict):
            out.append(Problem(rel, fence_line, check_id, "the block is not a JSON object"))
            continue
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            out.append(Problem(rel, line, check_id, f"the record is unreadable: {exc}"))
            continue
        for key in sorted(set(record) | set(shown)):
            if key not in shown:
                out.append(Problem(rel, line, check_id, f"the block omits {key!r}, which the record has"))
            elif key not in record:
                out.append(Problem(rel, line, check_id, f"the block shows {key!r}, which the record does not have"))
            elif shown[key] != record[key]:
                out.append(Problem(rel, line, check_id, f"{key!r} differs from the record"))
    return out


@lru_cache(maxsize=8)
def document_names(root: Path) -> frozenset[str]:
    """Every document file name in this tree, so a record named from another folder resolves."""
    return frozenset(path.name for path in markdown_files(root))


def check_file(root: Path, path: Path, *, strict_references: bool = False) -> list[Problem]:
    rel = path.relative_to(root)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [Problem(rel, 0, "", f"unreadable: {exc}")]

    problems: list[Problem] = []
    problems.extend(record_problems(root, rel, text))
    # A design chapter's code spans are claims about this tree like any other: the exemption it used to have let
    # `backend/tests/test_isolation_suite.py` sit in a chapter after the file was gone. The marker on a document or
    # on the paragraph under it is the only way a path here is not read, and it has to be written on purpose.
    # `--strict-references` reads a record's references one at a time instead of skipping the page, and it is off: the
    # page-wide exemption is what the job still applies, because narrowing it is a decision this mode exists to measure.
    record = is_historical(text)
    declarations = declared_references(text) if strict_references else {}
    quotes = quoted_occurrences(text) if strict_references else {}
    for number, line, is_claim in claim_lines(text, strict_references or not record):
        # A relative Markdown link is a claim about this tree, so it is always resolved, against this file's folder.
        for target in LINK.findall(line) + LINK_DEFINITION.findall(line):
            cleaned = strip_decorations(target)
            if not cleaned or "://" in cleaned or cleaned.startswith(("#", "/", "mailto:")):
                continue
            if not (path.parent / cleaned).exists():
                problems.append(Problem(rel, number, target, "link target does not exist"))
        if not is_claim:
            continue
        for span_index, _span, token in line_occurrences(line, strict_references):
            cleaned = strip_decorations(token)
            if strict_references and (number, span_index, cleaned) in quotes:
                continue  # the bound quotation span, and only that span
            if strict_references:
                if resolves(root, cleaned):
                    continue
                if not is_checkable(cleaned):
                    # Not anchored at a repository root. A bare file name is prose; a path with a directory and no
                    # declared base is neither prose nor proved, so it is named and left for a person to rule on.
                    if "/" in cleaned and cleaned.endswith(".md"):
                        declared = declarations.get(cleaned)
                        if declared is None:
                            OPEN.append((rel, number, cleaned, "no repository root and no base declared"))
                        else:
                            target, sha = declared
                            seen = reference_occurrences(text, cleaned)
                            why = (f"the reference occurs {seen} times in this record, so one declaration binds none"
                                   if seen != 1 else declaration_problem(root, cleaned, target, sha))
                            if seen == 1 and why is None:
                                PROVED.append((rel, number, cleaned, sha))
                            elif seen > 1:
                                OPEN.append((rel, number, cleaned, why))
                            else:
                                problems.append(Problem(rel, number, token, f"the declaration does not hold: {why}"))
                    continue
                candidates = abbreviation_candidates(root, cleaned.rstrip("/"))
                if len(candidates) == 1:
                    SETTLED.append((rel, number, cleaned, f"abbreviates the one file {candidates[0]}"))
                    continue
                if len(candidates) > 1:
                    OPEN.append((rel, number, cleaned,
                                 f"abbreviates {len(candidates)} files, so which one is not decided"))
                    continue
                if declared_tool_output(root, cleaned.rstrip("/")):
                    SETTLED.append((rel, number, cleaned,
                                    "a declared tool output: untracked, ignored, and written by the build"))
                    continue
                commit, unreadable = removal_proof(root, cleaned.rstrip("/"))
                if commit:
                    PROVED.append((rel, number, cleaned, commit))
                    continue
                if unreadable:
                    problems.append(Problem(rel, number, token,
                                            f"the removal evidence could not be read: {unreadable}"))
                    continue
                _approval_or_problem(rel, number, token, cleaned, text, problems,
                                     "named path does not exist: no removal proof")
                continue
            if resolves(root, cleaned):
                continue
            # A document is named from another folder as often as from its own: a record by `live-runs/<name>.md`,
            # an ADR by its file name. A name that is a document somewhere in this tree is a reference, not a
            # missing path. `image-scan.md` was neither, which is what this check is for.
            if cleaned.endswith(".md") and Path(cleaned).name in document_names(root):
                continue
            if is_checkable(token) or cleaned.endswith(".md"):
                _approval_or_problem(rel, number, token, cleaned, text, problems,
                                     "named path does not exist")
        # A document path in plain prose is the same claim as one in backticks, and the one this check used to miss.
        prose = LINK.sub(" ", LINK_DEFINITION.sub(" ", INLINE_CODE.sub(" ", line)))
        for token in BARE_DOC.findall(prose):
            cleaned = strip_decorations(token)
            if resolves(root, cleaned):
                continue
            if strict_references:
                commit, unreadable = removal_proof(root, cleaned)
                if commit:
                    PROVED.append((rel, number, cleaned, commit))
                    continue
                if unreadable:
                    problems.append(Problem(rel, number, token,
                                            f"the removal evidence could not be read: {unreadable}"))
                    continue
                _approval_or_problem(rel, number, token, cleaned, text, problems,
                                     "named path does not exist (bare prose path): no removal proof")
                continue
            _approval_or_problem(rel, number, token, cleaned, text, problems,
                                 "named path does not exist (bare prose path)")
    if strict_references:
        lines = text.splitlines()
        for (quote_line, _span, _token), original in sorted(quotes.items()):
            if not original_disposed(rel, original):
                problems.append(Problem(rel, quote_line, "quotation",
                                        "the quotation's original is unresolved and unapproved"))
        for number, line in prose_lines(text):
            if "docs-paths:" in line and "reference" in line and not DECLARATION.search(line):
                problems.append(Problem(rel, number, "docs-paths: reference",
                                        "the declaration is not in the accepted form"))
    for token in declarations:
        if reference_occurrences(text, token) == 0:
            problems.append(Problem(rel, 0, token, "the declaration names a reference this record does not carry"))
    return problems


#: The map every document under docs/ has to appear in.
MAP = "docs/README.md"
#: Collections that grow a file at a time and are listed by directory: a dated record, a numbered decision. The map
#: names the folder once, and the folder's own index is the list. Every other document is named on its own line.
LISTED_BY_DIRECTORY = ("docs/adr/", "docs/records/")


def map_problems(root: Path) -> list[Problem]:
    """A document under docs/ that the map does not name is a document nobody will find.

    The rule is what the map promises: it is "every document in this folder, one line each". A page added without a line
    was invisible, and three of them were added that way before this check existed. The two growing collections are the
    exception the map itself makes, because their index is the list: a dated record and a numbered decision are covered
    by the folder line.
    """
    map_path = root / MAP
    if not map_path.is_file():
        # A tree with no map has nothing for a document to be missing from: `--root` points at small test trees.
        return []
    try:
        text = map_path.read_text(encoding="utf-8")
    except OSError as exc:
        return [Problem(Path(MAP), 0, "", f"unreadable: {exc}")]
    named = set()
    for line in text.splitlines():
        for target in LINK.findall(line) + LINK_DEFINITION.findall(line):
            cleaned = strip_decorations(target)
            if cleaned:
                named.add((Path(MAP).parent / cleaned).as_posix().lstrip("./"))
    problems: list[Problem] = []
    for path in markdown_files(root):
        rel = path.relative_to(root).as_posix()
        if not rel.startswith("docs/") or rel == MAP:
            continue
        if any(rel.startswith(prefix) for prefix in LISTED_BY_DIRECTORY):
            continue
        if rel in named:
            continue
        # A folder the map links through its index page is covered the same way: the index is that folder's list, which
        # is how the seven design chapters are reached from one line.
        index = Path(rel).parent / "README.md"
        if (root / index).is_file() and any(
                (Path(rel).parent / strip_decorations(target)).as_posix().lstrip("./") == rel
                for target in LINK.findall((root / index).read_text(encoding="utf-8"))):
            continue
        problems.append(Problem(Path(rel), 0, rel, "no line for this document in docs/README.md"))
    return problems


def data_files(root: Path) -> list[Path]:
    """Every tracked JSON, YAML and Dockerfile, as git knows it.

    Markdown is not in this list: a document's references are read by :func:`check_file`, which understands code spans,
    links and prose. These files carry no markup, so the only claim this reads is a bare ``docs/...md`` token.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "*.json", "*.yml", "*.yaml", *DATA_NAMES],
            capture_output=True, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError):
        names = [p for p in root.rglob("*") if p.suffix in DATA_SUFFIXES or p.name in DATA_NAMES]
        return sorted(p for p in names if p.is_file() and not (NOT_IN_A_CHECKOUT & set(p.relative_to(root).parts)))
    return sorted(path for path in (root / name for name in listed.split("\0") if name) if path.is_file())


def check_data_file(root: Path, path: Path) -> list[Problem]:
    """A ``docs/...md`` token in a data file has to name a document that exists."""
    rel = path.relative_to(root).as_posix()
    if rel.startswith("docs/"):
        # A document's own references are read with the rest of the documents, where a code span and a link are told
        # apart from prose; reading it here as well would report the same reference twice.
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [Problem(Path(rel), 0, "", f"unreadable: {exc}")]
    problems: list[Problem] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for token in DATA_DOC.findall(line):
            cleaned = strip_decorations(token)
            if PLACEHOLDER.search(cleaned):
                continue
            if not (root / cleaned).is_file():
                problems.append(Problem(Path(rel), number, token, "named path does not exist"))
    return problems


def main(argv: list[str]) -> int:
    root = ROOT
    files: list[Path] = []
    strict_references = False
    unverified_base: str | None = None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--strict-references":
            strict_references = True
        elif arg == "--unverified-base":
            if not args:
                print("FAIL --unverified-base needs a revision")
                return 2
            unverified_base = args.pop(0)
        elif arg == "--root":
            if not args:
                print("FAIL --root needs a directory")
                return 2
            root = Path(args.pop(0)).resolve()
        else:
            files.append(Path(arg))
    if not root.is_dir():
        print(f"FAIL {root} is not a directory")
        return 2
    PROVED.clear()
    SETTLED.clear()
    OPEN.clear()
    APPROVED_UNVERIFIED.clear()
    APPROVALS.clear()
    # A run answers for the tree in front of it: the proofs and the abbreviation index are cached per process, so they
    # are cleared here rather than carried from a run that saw a different tree.
    removal_proof.cache_clear()
    abbreviation_candidates.cache_clear()
    declared_tool_output.cache_clear()
    global APPROVALS_ERROR
    APPROVALS_ERROR = None
    if unverified_base is not None:
        # Fail closed before reading a single document: a list that cannot be read is not an empty list, and running
        # without it would turn every approved reference back into a failure the approver already ruled on - or worse,
        # let a broken list read as a pass.
        loaded, APPROVALS_ERROR = load_approvals(root, unverified_base)
        if APPROVALS_ERROR is not None:
            print(f"FAIL {APPROVALS_ERROR}")
            return 1
        APPROVALS.extend(loaded)
    targets = files or markdown_files(root)
    problems = [p for f in targets
                for p in check_file(root, f if f.is_absolute() else root / f,
                                    strict_references=strict_references)]
    # A named file on the command line is checked as that file; the whole-tree run also reads the source comments,
    # which is where a reference to a document that moved goes unnoticed when only Markdown is read.
    sources = [] if files else python_files(root)
    problems.extend(p for f in sources
                    for p in check_source_file(root, f, strict_references=strict_references))
    data = [] if files else data_files(root)
    problems.extend(p for f in data for p in check_data_file(root, f))
    if not files and root == ROOT:
        # The whole-tree run of this repository is the one that can answer for the map: a single-file run checks that
        # file, and a `--root` at a test tree has no map to be complete.
        problems.extend(map_problems(root))
    for rel, number, reference, why in APPROVED_UNVERIFIED:
        print(f"UNVERIFIED {rel}:{number}: {reference} ({why})")
    for rel, number, reference, commit in PROVED:
        print(f"PROVED {rel}:{number}: {reference} was removed in {commit}")
    for rel, number, reference, why in SETTLED:
        print(f"PASS {rel}:{number}: {reference} ({why})")
    for rel, number, reference, why in OPEN:
        print(f"OPEN {rel}:{number}: {reference} ({why}: not classified)")
    for problem in problems:
        print(f"FAIL {problem}")
    def as_path(f: Path) -> Path:
        return f if f.is_absolute() else root / f

    historical = sum(1 for f in targets if is_historical(as_path(f).read_text(encoding="utf-8", errors="replace")))
    closed = sum(1 for f in targets if exemption_closed(as_path(f).read_text(encoding="utf-8", errors="replace")))
    if problems:
        print(f"{len(problems)} stale reference(s) in {len({p.path for p in problems})} file(s)")
        return 1
    if APPROVALS and OPEN:
        # With the form enabled, a reference nobody classified is an unresolved case, and an unresolved case is what
        # decides the run. Reporting it as OPEN and passing would make "no unexpected unresolved references" untrue
        # while the line still said ok.
        print(f"{len(OPEN)} unresolved reference(s) left for a person, so this run does not pass")
        return 1
    records = sum(record_block_count(as_path(f).read_text(encoding="utf-8", errors="replace")) for f in targets)
    print(f"ok: {len(targets)} document(s) and {len(sources)} source file(s), every repository path they name exists "
          f"(code spans read in every chapter; {historical} historical record(s) exempt, {closed} of them saying where "
          f"the record ends; "
          f"links read in all {len(targets)}; record blocks compared: {records}; "
          f"source comments and docstrings read in all {len(sources)}; data files read: {len(data)}"
          + (f"; strict references: {len(PROVED)} proved removed, {len(SETTLED)} settled by a declared form, "
             f"{len(OPEN)} left open)" if strict_references else "")
          + (f"; {len(APPROVED_UNVERIFIED)} approved unverified, {len(PROVED) + len(SETTLED)} verified, "
             f"{len(OPEN) + len(problems)} unresolved" if APPROVALS else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
