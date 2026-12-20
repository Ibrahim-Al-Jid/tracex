"""The five-line block a finding shows, proved to be the code that was scanned.

A finding's block is read from the snapshot the scan ran on, masked, and kept in the report body at publish time, so the
report and its PDF stay a pure function of the stored body and never read live source. The block is kept only when the
bytes read now hash to the digest the scan recorded for that file. A block that cannot be proved is not shown at all: a
report that shows the wrong code is worse than one that shows none, and an old scan is exactly where the two can drift.

Nothing here decides how a block looks. It decides whether the block is true.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The digest is the registry module's function, not a second copy: a capability manifest and a snippet proof
# must hash bytes the same way, and one implementation is how that stays true.
from tracex.deterministic.catalog import file_sha256 as file_sha256
from tracex.infrastructure.observability.redaction import REDACTED, redact_shapes

SNIPPET_REDACTION_VERSION = "whole-file-1"

#: Two lines above and two below the offending range, so a reader sees the setting in its context.
SNIPPET_CONTEXT_LINES = 2

#: The whole report's blocks together, not per finding. A scan with more findings than fit keeps the worst ones and says
#: how many it left out; the number is a report size, not a finding's size.
SNIPPET_CHARS_PER_REPORT = 20_000

#: Worst first. A report that has to drop blocks drops the least severe.
SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")


@dataclass(frozen=True)
class SnippetLine:
    """One line of the block: its number in the file, its text with secrets masked, and whether it is the finding."""

    number: int
    text: str
    offending: bool


@dataclass(frozen=True)
class Snippet:
    """A block proved against the digest the scan recorded for the file it came from."""

    path: str
    start_line: int
    end_line: int
    lines: tuple[SnippetLine, ...]
    digest: str
    masked_lines: int

    def as_body(self) -> dict[str, Any]:
        """The block as the report body stores it, with the state of its proof, so no renderer has to guess.

        ``verification`` is the whole of it: a block in a body was digest-verified against the scan that produced it, and
        a renderer that shows a block without saying so is showing a claim it cannot support.
        """
        return {"path": self.path, "start_line": self.start_line, "end_line": self.end_line,
                "digest": self.digest, "masked_lines": self.masked_lines, "verification": "digest_verified",
                "redaction_version": SNIPPET_REDACTION_VERSION,
                "lines": [{"number": line.number, "text": line.text, "offending": line.offending}
                          for line in self.lines]}


def _lines(text: str) -> list[str]:
    """The text split the way the tools count lines: only ``\\n`` ends a line.

    ``str.splitlines`` also breaks on form feed, the four information separators, NEL and the Unicode line and
    paragraph separators, while every tool that reports a locator counts ``\\n``. A file containing one of those
    characters was therefore numbered differently here than by the tool that named the line: with one, the two counts
    agreed and every line after it was compared against the wrong text, so the block showed a shifted line and counted a
    redaction that never happened; with two, the counts differed and the block was refused as
    ``redaction_unverified``, which says the redaction could not be verified when what happened is a disagreement about
    where a line ends (ERR-23).

    ``agents/models/scope.py`` carries this rule as ``split_lines`` for the same reason, and this module cannot import
    it: a feature module may not reach into the model layer, which ``tests/test_backend_boundaries.py`` enforces with no
    exception. So the rule is written here and a test holds the two to the same answer, which is what stops them
    drifting without an import between them.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _window(line_count: int, start_line: int, end_line: int) -> tuple[int, int] | None:
    """The line range a block shows, or None when the locator names a line the file does not have.

    A block is never shorter than the context allows and never starts below line 1: a one-line finding at the top of a
    file shows three lines, not a negative line number.

    Both ends of that sentence used to be false in one direction each, and both produced a block that claimed more than
    it showed. A start line past the end of the file clamped the *last* line to the file's length and left the first
    where it was, so the range came out inverted and empty while the caller still reported ``shown`` and the body still
    stored ``digest_verified`` with no lines (ERR-06). A start line of 0 clamped to line 1 and produced lines 1 and 2 -
    a block with no offending line in it, presented as the finding's own (UNC-08). A locator outside the file is now a
    refusal with a name, in both directions.
    """
    if start_line < 1 or start_line > line_count:
        return None
    first = max(1, start_line - SNIPPET_CONTEXT_LINES)
    last = min(line_count, max(end_line, start_line) + SNIPPET_CONTEXT_LINES)
    return first, last


def read_snippet(snap_root: Path, path: str, start_line: int, end_line: int,
                 expected_digest: str) -> tuple[Snippet | None, str]:
    """Read one block, or say why there is none: ``shown``, ``file_missing``, ``digest_mismatch``, ``not_text``,
    ``line_out_of_range``.

    ``expected_digest`` is the digest the scan recorded for that file when it read it. The block is returned only when
    the bytes on disk now hash to that same value, which is what proves the block is the code that was scanned and not
    the code the repository holds today.
    """
    try:
        root = snap_root.resolve()
        file_path = (snap_root / path).resolve()
        # Fail closed, twice over. A path that leaves the snapshot is not the scan's code however it got here, and any
        # failure to read or hash it means there is no block: never a block from a path that happens to exist.
        if not file_path.is_relative_to(root):
            return None, "outside_snapshot"
        raw = file_path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
    except OSError:
        return None, "file_missing"
    except (RuntimeError, ValueError):  # a symlink loop, a path too long, an unhashable name
        return None, "unreadable"
    if digest != expected_digest:
        return None, "digest_mismatch"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not_text"
    file_lines = _lines(text)
    if not file_lines:
        return None, "file_missing"
    # Mask before cutting the window, including when the window begins inside a multiline value.
    safe_text, _ = redact_shapes("\n".join(file_lines))
    safe_lines = _lines(safe_text)
    if len(safe_lines) != len(file_lines):
        return None, "redaction_unverified"
    window = _window(len(file_lines), start_line, end_line)
    if window is None:
        # A tool that reports a line past the end of the file - a stale rule, a generated map, an off-by-one in a
        # normaliser - gets a status that says so, rather than an empty block marked shown and verified (ERR-06).
        return None, "line_out_of_range"
    first, last = window
    lines: list[SnippetLine] = []
    masked = 0
    for number in range(first, last + 1):
        safe_line = safe_lines[number - 1]
        changed = safe_line != file_lines[number - 1]
        masked += changed
        lines.append(SnippetLine(number=number, text=REDACTED if changed and not safe_line.strip() else safe_line,
                                 offending=start_line <= number <= max(end_line, start_line)))
    return Snippet(path=path, start_line=first, end_line=last, lines=tuple(lines), digest=expected_digest,
                   masked_lines=masked), "shown"


def _rank(severity: str | None) -> int:
    try:
        return SEVERITY_ORDER.index(str(severity))
    except ValueError:
        return len(SEVERITY_ORDER)


def attach_snippets(snap_root: Path, findings: Iterable[dict[str, Any]], *,
                    limit: int = SNIPPET_CHARS_PER_REPORT) -> dict[str, int]:
    """Attach a proved block to each finding, worst first, until the report's budget is spent.

    Each finding gains ``snippet`` (the block or None) and ``snippet_status`` (why). A finding with no line locator, or
    one whose file the scan could not prove, says so instead of showing something a reader would take as the code. The
    return value counts how each finding was handled, so the caller can put the numbers in the report's limitations.
    """
    counts: dict[str, int] = {}
    spent = 0
    ordered = sorted(findings, key=lambda f: (_rank(f.get("severity")), str(f.get("finding_id"))))
    for finding in ordered:
        locator = finding.get("locator") or {}
        path, start_line, end_line = locator.get("path"), locator.get("start_line"), locator.get("end_line")
        expected = finding.get("evidence_digest")
        if not path or start_line is None or end_line is None or not expected:
            finding["snippet"], finding["snippet_status"] = None, "no_line_locator"
        else:
            snippet, status = read_snippet(snap_root, str(path), int(start_line), int(end_line), str(expected))
            if snippet is None:
                finding["snippet"], finding["snippet_status"] = None, status
            else:
                size = sum(len(line.text) for line in snippet.lines)
                if spent + size > limit:
                    finding["snippet"], finding["snippet_status"] = None, "size_cap"
                else:
                    spent += size
                    finding["snippet"], finding["snippet_status"] = snippet.as_body(), "shown"
        counts[finding["snippet_status"]] = counts.get(finding["snippet_status"], 0) + 1
    return counts
