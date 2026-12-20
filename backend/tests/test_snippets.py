"""The block a finding shows is the code that was scanned, or there is no block.

The digest is the whole of it: a block read from a file that no longer hashes to what the scan recorded is not shown,
because the report would then be describing code nobody scanned. The rest is shape (two lines of context, clamped to the
file), masking (a secret is never stored), and the report's budget (worst findings first).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from tracex.modules.reviews.snippets import (
    SNIPPET_CHARS_PER_REPORT,
    attach_snippets,
    read_snippet,
)

SOURCE = """const express = require('express');
const session = require('express-session');
const app = express();
const sessionConfig = {
  secret: 'k',
  cookie: { secure: false, httpOnly: true },
};
app.use(session(sessionConfig));
module.exports = app;
"""


def _write(root: Path, name: str, text: str) -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_block_is_the_offending_line_and_two_each_side(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 6, 6, digest)
    assert status == "shown"
    assert snippet is not None
    assert (snippet.start_line, snippet.end_line) == (4, 8)
    assert [line.number for line in snippet.lines] == [4, 5, 6, 7, 8]
    assert [line.offending for line in snippet.lines] == [False, False, True, False, False]
    assert snippet.lines[2].text == "  cookie: { secure: false, httpOnly: true },"
    assert snippet.digest == digest


def test_a_block_never_reaches_past_the_file(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 1, 1, digest)
    assert status == "shown" and snippet is not None
    assert (snippet.start_line, snippet.end_line) == (1, 3)
    snippet, status = read_snippet(tmp_path, "app.js", 9, 9, digest)
    assert status == "shown" and snippet is not None
    assert (snippet.start_line, snippet.end_line) == (7, 9)


def test_a_file_that_changed_after_the_scan_gets_no_block(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    _write(tmp_path, "app.js", SOURCE.replace("secure: false", "secure: true"))
    snippet, status = read_snippet(tmp_path, "app.js", 6, 6, digest)
    assert snippet is None
    assert status == "digest_mismatch"


def test_a_file_the_scan_never_read_gets_no_block(tmp_path: Path) -> None:
    snippet, status = read_snippet(tmp_path, "missing.js", 3, 3, "0" * 64)
    assert snippet is None
    assert status == "file_missing"


def test_a_secret_in_the_block_is_masked_before_it_is_stored(tmp_path: Path) -> None:
    # The synthetic canary the redaction tests use, composed here so no scanner sees a value shaped like a key in the
    # test file itself: the masker still sees the canary shape at run time.
    canary = "TXCANARY-" + "abcdef123456"
    source = SOURCE.replace("secret: 'k'", "secret: '" + canary + "'")
    digest = _write(tmp_path, "app.js", source)
    snippet, status = read_snippet(tmp_path, "app.js", 6, 6, digest)
    assert status == "shown" and snippet is not None
    stored = " ".join(line.text for line in snippet.lines)
    assert canary not in stored
    assert snippet.masked_lines == 1


def test_redaction_precedes_the_window_and_preserves_source_lines(tmp_path: Path) -> None:
    fragments = [f"SYNTHETIC_BLOCK_FRAGMENT_{index}" for index in range(5)]
    source = "\r\n".join(["// before", "-----BEGIN PRIVATE KEY-----", *fragments,
                           "-----END PRIVATE KEY-----", "// after", ""])
    (tmp_path / "app.js").write_bytes(source.encode())
    digest = hashlib.sha256(source.encode()).hexdigest()
    snippet, status = read_snippet(tmp_path, "app.js", 6, 6, digest)
    assert status == "shown" and snippet is not None
    assert [(line.number, line.offending) for line in snippet.lines] == [(4, False), (5, False), (6, True), (7, False), (8, False)]
    assert all(line.text == "[REDACTED]" for line in snippet.lines)
    assert snippet.masked_lines == 5
    assert snippet.as_body()["redaction_version"] == "whole-file-1"


def _finding(fid: str, severity: str, start: int = 6, digest: str = "", path: str = "app.js") -> dict:
    return {"finding_id": fid, "severity": severity,
            "locator": {"path": path, "start_line": start, "end_line": start}, "evidence_digest": digest}


def test_the_budget_is_spent_worst_first_and_says_what_it_left_out(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    findings = [_finding("low-1", "low", digest=digest), _finding("crit-1", "critical", digest=digest),
                _finding("high-1", "high", digest=digest)]
    # Room for one block only (the block is 116 characters): the critical finding gets it, the other two say why not.
    counts = attach_snippets(tmp_path, findings, limit=150)
    by_id = {f["finding_id"]: f for f in findings}
    assert by_id["crit-1"]["snippet_status"] == "shown"
    assert by_id["crit-1"]["snippet"]["lines"][2]["offending"] is True
    assert by_id["high-1"]["snippet_status"] == "size_cap"
    assert by_id["low-1"]["snippet_status"] == "size_cap"
    assert counts == {"shown": 1, "size_cap": 2}


def test_a_finding_without_a_line_is_not_given_a_block(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    dependency = {"finding_id": "dep-1", "severity": "high", "locator": {"package": "lodash", "version": "4.17.0"},
                  "evidence_digest": digest}
    counts = attach_snippets(tmp_path, [dependency])
    assert dependency["snippet"] is None
    assert dependency["snippet_status"] == "no_line_locator"
    assert counts == {"no_line_locator": 1}


def test_a_finding_whose_file_cannot_be_proved_says_so_rather_than_showing_it(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    _write(tmp_path, "app.js", SOURCE + "// edited\n")
    finding = _finding("f-1", "high", digest=digest)
    attach_snippets(tmp_path, [finding])
    assert finding["snippet"] is None
    assert finding["snippet_status"] == "digest_mismatch"


def test_the_default_budget_is_the_report_size_and_not_a_finding_size() -> None:
    assert SNIPPET_CHARS_PER_REPORT == 20_000


def test_a_path_outside_the_snapshot_gets_no_block(tmp_path: Path) -> None:
    """A locator that points out of the snapshot is not the scan's code, however it got there."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "app.js").write_text(SOURCE, encoding="utf-8")
    digest = hashlib.sha256((outside / "app.js").read_bytes()).hexdigest()
    root = tmp_path / "root"
    root.mkdir()
    snippet, status = read_snippet(root, "../outside/app.js", 6, 6, digest)
    assert snippet is None
    assert status == "outside_snapshot"


def test_a_file_that_cannot_be_read_gets_no_block(tmp_path: Path) -> None:
    """Fail closed: a directory where the locator says a file is, is not a block."""
    (tmp_path / "app.js").mkdir()
    snippet, status = read_snippet(tmp_path, "app.js", 1, 1, "0" * 64)
    assert snippet is None
    assert status in ("file_missing", "unreadable")


def test_a_block_says_it_was_digest_verified(tmp_path: Path) -> None:
    """A renderer must never show a block without saying what proved it."""
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 6, 6, digest)
    assert status == "shown" and snippet is not None
    body = snippet.as_body()
    assert body["verification"] == "digest_verified"
    assert body["digest"] == digest


def test_a_line_past_the_end_of_the_file_is_refused_rather_than_shown_empty(tmp_path: Path) -> None:
    """ERR-06: the range came out inverted, the loop yielded nothing, and the block was stored as shown and verified."""
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 50, 50, digest)
    assert snippet is None
    assert status == "line_out_of_range"


def test_a_line_of_zero_is_refused_rather_than_showing_the_first_two_lines(tmp_path: Path) -> None:
    """UNC-08: a locator with no line produced lines 1 and 2, neither of them the finding, under a verified block."""
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 0, 0, digest)
    assert snippet is None
    assert status == "line_out_of_range"


def test_the_last_line_of_a_file_is_still_a_line_that_shows(tmp_path: Path) -> None:
    """The boundary is the file's own length, not one short of it."""
    digest = _write(tmp_path, "app.js", SOURCE)
    snippet, status = read_snippet(tmp_path, "app.js", 9, 9, digest)
    assert status == "shown" and snippet is not None
    assert (snippet.start_line, snippet.end_line) == (7, 9)


def test_a_refused_block_is_counted_so_the_limitations_name_it(tmp_path: Path) -> None:
    digest = _write(tmp_path, "app.js", SOURCE)
    finding = {"finding_id": "f1", "severity": "high", "evidence_digest": digest,
               "locator": {"path": "app.js", "start_line": 50, "end_line": 50}}
    counts = attach_snippets(tmp_path, [finding])
    assert counts == {"line_out_of_range": 1}
    assert finding["snippet"] is None and finding["snippet_status"] == "line_out_of_range"


def test_a_form_feed_does_not_shift_the_lines_of_a_block(tmp_path: Path) -> None:
    """ERR-23: `splitlines` breaks on a form feed, the tools count `\\n`, so every line after one was compared wrongly."""
    text = "a = 1\nb = 2\n\x0cc = 3\nd = 4\n"
    digest = _write(tmp_path, "form.py", text)
    snippet, status = read_snippet(tmp_path, "form.py", 3, 3, digest)
    assert status == "shown" and snippet is not None
    # Lines 1 to 4 of the file as the tools number them, with the form feed kept inside line 3 where it belongs.
    assert [line.number for line in snippet.lines] == [1, 2, 3, 4]
    assert snippet.lines[2].text == "\x0cc = 3"
    assert [line.offending for line in snippet.lines] == [False, False, True, False]
    assert snippet.masked_lines == 0  # nothing was masked, so nothing may be counted as masked


def test_two_form_feeds_no_longer_read_as_a_failed_redaction(tmp_path: Path) -> None:
    """The block was refused with `redaction_unverified`, which blamed the redaction for a line-splitting disagreement."""
    text = "a\n\x0cb\n\x0cc\nd\n"
    digest = _write(tmp_path, "feeds.py", text)
    snippet, status = read_snippet(tmp_path, "feeds.py", 3, 3, digest)
    assert status == "shown" and snippet is not None
    assert [line.number for line in snippet.lines] == [1, 2, 3, 4]
    assert snippet.masked_lines == 0


def test_the_line_rule_here_and_the_one_the_model_side_uses_agree() -> None:
    """The module cannot import the rule, so a test holds the two answers together instead."""
    from tracex.agents.models.scope import split_lines
    from tracex.modules.reviews.snippets import _lines

    for text in ("a\nb\n", "a\nb", "", "\n", "a\r\nb\r\n", "a\x0cb\nc\n", "a\u2028b\nc\n", "a\x85b\n"):
        assert _lines(text) == split_lines(text), repr(text)
