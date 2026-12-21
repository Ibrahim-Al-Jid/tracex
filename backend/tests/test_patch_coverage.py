"""The patch-coverage decision: the lines a change adds, and only those.

The measurement itself needs the test shards' coverage files, which a CI run produces. What is tested here is what the
gate does with them: which lines of a diff count, which files are measured, and when the share is under the floor.

A replacement is not an addition, and only one shape of replacement is exempt: a block with exactly one removed line and
one added line where both lines carry a real comment token in their own file and the text before that token is identical.
Every test below that is about a replacement supplies the two file versions, because that is the only way the gate can
know where a comment really begins.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

from tracex.core.limits import repo_root

REPO = repo_root()
_SPEC = importlib.util.spec_from_file_location("patch_coverage", REPO / "scripts" / "patch_coverage.py")
patch = importlib.util.module_from_spec(_SPEC)  # type: ignore[arg-type]
_SPEC.loader.exec_module(patch)  # type: ignore[union-attr]

DEMO = "backend/src/tracex/demo.py"

DIFF = """diff --git a/backend/src/tracex/demo.py b/backend/src/tracex/demo.py
--- a/backend/src/tracex/demo.py
+++ b/backend/src/tracex/demo.py
@@ -10,2 +10,4 @@ def existing():
     unchanged = 1
+added_one = 2
+added_two = 3
@@ -40,0 +45,1 @@ def later():
+added_three = 4
diff --git a/backend/tests/test_demo.py b/backend/tests/test_demo.py
--- a/backend/tests/test_demo.py
+++ b/backend/tests/test_demo.py
@@ -1,0 +2,1 @@
+def test_added():
diff --git a/backend/migrations/versions/0099_x.py b/backend/migrations/versions/0099_x.py
--- a/backend/migrations/versions/0099_x.py
+++ b/backend/migrations/versions/0099_x.py
@@ -1,0 +2,1 @@
+op = 1
"""

#: A file whose line 4 is an `except` clause and whose line 8 is a return. The replacement tests below rewrite one line of
#: it, so every line number in their hunks is the number the whole-file tokenizer sees.
OLD = """def handler():
    try:
        return work()
    except Exception as exc:
        return 500


def later():
    return 1
"""


def coverage(executed: list[int], missing: list[int], path: str = "src/tracex/demo.py") -> dict:
    return {"files": {path: {"executed_lines": executed, "missing_lines": missing}}}


def one_hunk(old_line: int, new_line: int, removed: str, added: str) -> str:
    """A diff with one replaced line, in the shape `git diff --unified=0` writes it."""
    return (
        f"diff --git a/{DEMO} b/{DEMO}\n"
        f"--- a/{DEMO}\n"
        f"+++ b/{DEMO}\n"
        f"@@ -{old_line} +{new_line} @@\n"
        f"-{removed}\n"
        f"+{added}\n"
    )


def reader(old: str, new: str) -> Callable[[str], tuple[str | None, str | None]]:
    return lambda path: (old, new)


def test_only_the_added_lines_are_counted_and_they_are_the_ones_the_diff_marks() -> None:
    files = patch.added_lines(DIFF)
    assert files[DEMO] == {11, 12, 45}
    assert files["backend/tests/test_demo.py"] == {2}


def test_a_test_or_a_migration_is_not_what_this_measures() -> None:
    files = patch.measured(patch.added_lines(DIFF))
    assert list(files) == [DEMO]


def test_a_change_that_covers_what_it_adds_passes() -> None:
    problems, covered, total = patch.report(coverage([11, 12, 45], []), patch.measured(patch.added_lines(DIFF)))
    assert (problems, covered, total) == ([], 3, 3)


def test_an_added_line_that_never_ran_is_named() -> None:
    problems, covered, total = patch.report(coverage([11, 12], [45]), patch.measured(patch.added_lines(DIFF)))
    assert (covered, total) == (2, 3)
    assert len(problems) == 1 and "45" in problems[0]


def test_a_comment_or_a_blank_line_is_not_a_line_a_test_can_cover() -> None:
    # The diff adds three lines; the report calls only one of them executable, so only that one is measured.
    problems, covered, total = patch.report(coverage([11], []), patch.measured(patch.added_lines(DIFF)))
    assert (problems, covered, total) == ([], 1, 1)


def test_a_file_the_report_names_absolutely_is_the_same_file() -> None:
    """A file a test imports from outside backend/ is recorded by its absolute path, and it is still that file."""
    report = {"files": {"/home/runner/work/tracex/tracex/scripts/demo.py": {"executed_lines": [11], "missing_lines": []}}}
    files = {"scripts/demo.py": {11}}
    assert patch.report(report, files, "/home/runner/work/tracex/tracex") == ([], 1, 1)
    problems, covered, total = patch.report(report, files, "")
    assert problems and (covered, total) == (0, 0)


def test_a_file_the_report_does_not_mention_is_a_failure_not_a_zero() -> None:
    problems, _, _ = patch.report({"files": {}}, patch.measured(patch.added_lines(DIFF)))
    assert len(problems) == 1 and "does not mention" in problems[0]


def test_the_floor_is_read_from_the_constant_and_is_a_patch_floor(tmp_path: Path, monkeypatch) -> None:
    assert patch.FLOOR == 90.0
    # Two of three lines is 66%, under the floor; the same three lines all covered is not.
    coverage_file = tmp_path / "coverage.json"
    coverage_file.write_text(json.dumps(coverage([11, 12], [45])), encoding="utf-8")
    monkeypatch.setattr(patch, "measured", lambda files, roots=patch.MEASURED: {DEMO: {11, 12, 45}})
    monkeypatch.setattr(patch.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": DIFF, "stderr": "", "returncode": 0})())
    assert patch.main(["--coverage-json", str(coverage_file)]) == 1
    coverage_file.write_text(json.dumps(coverage([11, 12, 45], [])), encoding="utf-8")
    assert patch.main(["--coverage-json", str(coverage_file)]) == 0


def test_a_trailing_comment_rewritten_on_an_uncovered_line_is_not_added_code() -> None:
    """Both files carry a real comment token on that line and the text before it is the same, so nothing was added."""
    old = OLD.replace("    except Exception as exc:", "    except Exception as exc:  # noqa: BLE001")
    new = OLD.replace("    except Exception as exc:",
                      "    except Exception as exc:  # noqa: BLE001 - a timeout answers 503, anything else 500")
    diff = one_hunk(4, 4, "    except Exception as exc:  # noqa: BLE001",
                    "    except Exception as exc:  # noqa: BLE001 - a timeout answers 503, anything else 500")
    assert patch.added_lines(diff, reader(old, new)) == {}


def test_a_comment_added_to_a_line_that_had_none_is_not_added_code() -> None:
    """The new side carries the comment and the old line is the same code, so only the comment is new."""
    new = OLD.replace("    except Exception as exc:",
                      "    except Exception as exc:  # a timeout answers 503, anything else 500")
    diff = one_hunk(4, 4, "    except Exception as exc:",
                    "    except Exception as exc:  # a timeout answers 503, anything else 500")
    assert patch.line_facts(OLD)[4] == patch.Line(None, True, False)
    assert patch.added_lines(diff, reader(OLD, new)) == {}


def test_the_whitespace_before_a_comment_token_is_not_compared() -> None:
    """The stated limit: interstitial whitespace before the token is not compared, because it cannot change the tree."""
    old = OLD.replace("        return work()", "        value = 1  # a reason")
    new = OLD.replace("        return work()", "        value = 1      # a reason")
    diff = one_hunk(3, 3, "        value = 1  # a reason", "        value = 1      # a reason")
    assert patch.added_lines(diff, reader(old, new)) == {}


def test_a_change_in_indentation_is_still_added_code() -> None:
    """Leading whitespace is compared exactly, so a line that moved into a block is a change."""
    old = OLD.replace("        return work()", "        value = 1  # a reason")
    new = OLD.replace("        return work()", "            value = 1  # a reason")
    diff = one_hunk(3, 3, "        value = 1  # a reason", "            value = 1  # a reason")
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_real_statement_change_that_carries_a_comment_is_still_added_code() -> None:
    """A line with a comment on both sides is not a comment-only line: `compute()` became `compute_fast()`."""
    old = OLD.replace("        return work()", "        value = compute()  # keep it cheap")
    new = OLD.replace("        return work()", "        value = compute_fast()  # keep it cheap")
    diff = one_hunk(3, 3, "        value = compute()  # keep it cheap", "        value = compute_fast()  # keep it cheap")
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_hash_inside_a_string_literal_is_not_a_comment() -> None:
    old = OLD.replace("        return work()", '        marker = "a # b"')
    new = OLD.replace("        return work()", '        marker = "a # c"')
    diff = one_hunk(3, 3, '        marker = "a # b"', '        marker = "a # c"')
    assert patch.line_facts(old)[3] == patch.Line(None, True, False)
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_hash_at_the_start_of_a_line_inside_a_multi_line_string_is_not_a_comment() -> None:
    """The case a per-line tokenizer gets wrong: this line tokenizes alone as a comment and is string content here."""
    old = 'def handler():\n    """Doc.\n\n    # not a comment\n    """\n    return 1\n'
    new = 'def handler():\n    """Doc.\n\n    # not a comment, edited\n    """\n    return 1\n'
    diff = one_hunk(4, 4, "    # not a comment", "    # not a comment, edited")
    assert patch.line_facts(old)[4] == patch.Line(None, False, True)
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {4}}


def test_a_trailing_whitespace_only_replacement_is_still_added_code() -> None:
    """No comment token on the new side, so no exemption is considered: a whitespace edit is an edit."""
    old = OLD.replace("        return work()", "        return 1")
    new = OLD.replace("        return work()", "        return 1   ")
    diff = one_hunk(3, 3, "        return 1", "        return 1   ")
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_block_with_two_removals_and_two_additions_counts_its_added_lines() -> None:
    """Nothing in the diff says which removal corresponds to which addition, so no pair is exempt."""
    old = OLD.replace("        return work()", "        first = 1\n        second = 2")
    new = OLD.replace("        return work()", "        first = 1  # one\n        second = 2  # two")
    diff = (
        f"diff --git a/{DEMO} b/{DEMO}\n--- a/{DEMO}\n+++ b/{DEMO}\n@@ -3,2 +3,2 @@\n"
        "-        first = 1\n-        second = 2\n+        first = 1  # one\n+        second = 2  # two\n"
    )
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3, 4}}


def test_a_file_that_will_not_tokenize_counts_every_added_line() -> None:
    """Fail closed: a file whose comments cannot be found is a file whose every added line counts."""
    old = OLD.replace("        return work()", "        return 1")
    new = 'def handler():\n    """Unterminated.\n        return 1  # a comment the file never closes\n'
    diff = one_hunk(3, 3, "        return 1", "        return 1  # a comment the file never closes")
    assert patch.line_facts(new) is None
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_pair_is_not_exempt_without_the_two_file_versions() -> None:
    """No reader, or a reader that cannot supply a side, means nothing is established and nothing is exempted."""
    diff = one_hunk(4, 4, "    except Exception as exc:", "    except Exception as exc:  # a reason")
    assert patch.added_lines(diff) == {DEMO: {4}}
    assert patch.added_lines(diff, lambda path: (None, None)) == {DEMO: {4}}
    assert patch.added_lines(diff, lambda path: (OLD, None)) == {DEMO: {4}}


def test_an_insertion_and_a_moved_line_are_still_added_code() -> None:
    """Nothing was removed above the insertion, and a line that only moved arrives in a different block."""
    old = OLD.replace("        return work()", "        return work()\n        moved = 1")
    new = OLD.replace("        return work()", "        return work()\n        inserted = 2").replace(
        "def later():\n    return 1", "def later():\n    return 1\n    moved = 1"
    )
    diff = (
        f"diff --git a/{DEMO} b/{DEMO}\n--- a/{DEMO}\n+++ b/{DEMO}\n"
        "@@ -4,0 +5,1 @@\n+        inserted = 2\n"
        "@@ -9,0 +11,1 @@\n+    moved = 1\n"
    )
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {5, 11}}


def test_a_comment_only_replacement_passes_while_the_report_calls_its_line_missing(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """The uncovered line the replacement touches is not counted, so a comment-only change is not asked to cover it."""
    new = OLD.replace("    except Exception as exc:",
                      "    except Exception as exc:  # a timeout answers 503, anything else 500")
    diff = one_hunk(4, 4, "    except Exception as exc:",
                    "    except Exception as exc:  # a timeout answers 503, anything else 500")
    coverage_file = tmp_path / "coverage.json"
    coverage_file.write_text(json.dumps(coverage([], [4])), encoding="utf-8")
    monkeypatch.setattr(patch.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": diff, "stderr": "", "returncode": 0})())
    monkeypatch.setattr(patch, "file_reader", lambda base, head="HEAD": reader(OLD, new))
    assert patch.main(["--coverage-json", str(coverage_file)]) == 0
    assert "nothing to cover" in capsys.readouterr().out


def test_a_file_header_is_a_block_boundary_and_not_a_removed_line() -> None:
    """A file header's `---` line is not a removed line, so the block before it stays one-for-one."""
    old = OLD.replace("    except Exception as exc:", "    except Exception as exc:  # noqa: BLE001")
    new = OLD.replace("    except Exception as exc:",
                      "    except Exception as exc:  # noqa: BLE001 - a timeout answers 503, anything else 500")
    diff = (
        f"diff --git a/{DEMO} b/{DEMO}\n--- a/{DEMO}\n+++ b/{DEMO}\n@@ -4 +4 @@\n"
        "-    except Exception as exc:  # noqa: BLE001\n"
        "+    except Exception as exc:  # noqa: BLE001 - a timeout answers 503, anything else 500\n"
        "diff --git a/scripts/demo.py b/scripts/demo.py\n--- a/scripts/demo.py\n+++ b/scripts/demo.py\n"
        "@@ -1 +1 @@\n-old = 1\n+old = 2\n"
    )
    files = patch.added_lines(diff, lambda path: (old, new) if path == DEMO else ("old = 1\n", "old = 2\n"))
    assert files == {"scripts/demo.py": {1}}


def test_a_comment_removed_from_a_line_is_still_added_code() -> None:
    """Conservative and deliberate: the rule needs a comment token on the side it exempts, so a removal counts."""
    old = OLD.replace("        return work()", "        value = 1  # a reason")
    new = OLD.replace("        return work()", "        value = 1")
    diff = one_hunk(3, 3, "        value = 1  # a reason", "        value = 1")
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_the_two_anchors_are_full_object_ids_and_both_reads_use_them(monkeypatch) -> None:
    """The files come from two commits, resolved once, never from the working tree."""
    seen: list[tuple[str, ...]] = []

    def fake(*args, **kwargs):
        command = tuple(args[0])
        seen.append(command)
        stdout = {"rev-parse": "head-sha\n", "merge-base": "base-sha\n"}.get(command[1], "")
        return type("R", (), {"stdout": stdout, "stderr": "", "returncode": 0})()

    monkeypatch.setattr(patch.subprocess, "run", fake)
    assert patch.anchors("origin/main") == ("base-sha", "head-sha")
    assert ("git", "rev-parse", "HEAD") in seen
    read = patch.file_reader("base-sha", "head-sha")
    read("scripts/x.py")
    assert ("git", "show", "base-sha:scripts/x.py") in seen
    assert ("git", "show", "head-sha:scripts/x.py") in seen


def test_a_comment_only_replacement_in_a_file_this_gate_does_not_measure_is_counted() -> None:
    """A YAML or Markdown `#` is a different language's comment: exempting it would change what this gate reports."""
    old = "key: value  # note\nother: 1\n"
    new = "key: value  # a longer note\nother: 1\n"
    diff = (
        "diff --git a/docs/example.yml b/docs/example.yml\n--- a/docs/example.yml\n+++ b/docs/example.yml\n"
        "@@ -1 +1 @@\n-key: value  # note\n+key: value  # a longer note\n"
    )
    assert patch.added_lines(diff, lambda path: (old, new)) == {"docs/example.yml": {1}}


def test_a_string_content_line_is_not_accepted_as_code() -> None:
    """The old side has no token of its own, so nothing establishes it as code even though the text matches."""
    old = 'def handler():\n    """Doc.\n    note = 1\n    """\n    return 1\n'
    new = 'def handler():\n    """Doc."""\n    note = 1  # now code\n    return 1\n'
    assert patch.line_facts(old)[3] == patch.Line(None, False, True)
    assert patch.line_facts(new)[3] == patch.Line(14, True, False)
    removed = ("-", 3, 0, "    note = 1")
    added = ("+", 0, 3, "    note = 1  # now code")
    assert patch._only_the_comment(DEMO, removed, added, reader(old, new), {}) is False


def test_a_pure_comment_line_replaced_by_another_is_counted() -> None:
    """It has no code token, so it is not exempt. That costs nothing: a pure comment is never in the executable set."""
    old = "def handler():\n    # a note\n    return 1\n"
    new = "def handler():\n    # a longer note\n    return 1\n"
    diff = one_hunk(2, 2, "    # a note", "    # a longer note")
    assert patch.line_facts(old)[2] == patch.Line(4, False, False)
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {2}}


def test_a_line_inside_a_multi_line_fstring_is_never_exempt() -> None:
    """Spanned rows are refused, and the shape is the same under both tokenizers: STRING here, FSTRING_MIDDLE on 3.12."""
    old = 'def handler():\n    text = f"""Doc.\n    note = 1\n    """\n    return 1\n'
    new = 'def handler():\n    text = f"""Doc."""\n    note = 1  # now code\n    return 1\n'
    assert patch.line_facts(old)[3].spanned is True
    removed = ("-", 3, 0, "    note = 1")
    added = ("+", 0, 3, "    note = 1  # now code")
    assert patch._only_the_comment(DEMO, removed, added, reader(old, new), {}) is False


def test_a_line_that_ends_a_multi_line_string_is_not_exempt() -> None:
    """The closing row is covered by the string token, so a comment added after it does not make the pair comment-only."""
    old = 'def handler():\n    """Doc.\n    more\n    """\n    return 1\n'
    new = 'def handler():\n    """Doc.\n    more\n    """  # closed\n    return 1\n'
    diff = one_hunk(4, 4, '    """', '    """  # closed')
    assert patch.line_facts(old)[4].spanned is True
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {4}}


def test_a_line_that_starts_a_multi_line_string_after_code_is_not_exempt() -> None:
    """The opening row carries code tokens and is covered by the string token, so the row is not a statement."""
    old = 'def handler():\n    text = """Doc.\n    more\n    """\n    return 1\n'
    new = 'def handler():\n    text = """Doc.  # open\n    more\n    """\n    return 1\n'
    diff = one_hunk(2, 2, '    text = """Doc.', '    text = """Doc.  # open')
    facts = patch.line_facts(old)[2]
    assert facts.code is True and facts.spanned is True
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {2}}


def test_the_syntax_tree_marks_every_row_of_a_string_that_spans_lines() -> None:
    """The rows the tree reports, shape by shape, including the row no token covers."""
    assert patch.string_rows('x = """a\nb"""\n') == {1, 2}
    assert patch.string_rows('x = f"""a\nb\nc"""\n') == {1, 2, 3}
    # The case a token-only guard misses on 3.12: the interpolation's interior rows carry no spanning token.
    assert patch.string_rows('x = f"""a{\n1 +\n2\n}b"""\n') == {1, 2, 3, 4}
    assert patch.string_rows('raise ValueError("bad")\n') == set()
    assert patch.string_rows('def f():\n    """Doc.\n    more\n    end\n    """\n    return 1\n') == {2, 3, 4, 5}
    assert patch.string_rows('x = """a\nb"""  # note\n') == {1, 2}


def test_a_multi_line_fstring_interior_row_is_counted() -> None:
    """The row the token-only guard would have let through on 3.12, refused through the tree on either interpreter."""
    old = 'x = f"""a{\n1 +\n2\n}b"""\n'
    new = 'x = f"""a{\n1 +\n2  # note\n}b"""\n'
    diff = one_hunk(3, 3, "2", "2  # note")
    assert patch.line_facts(old)[3].spanned is True
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {3}}


def test_a_code_line_carrying_a_single_line_string_is_still_exempt() -> None:
    """A single-line string does not make its line depend on another line, so the row stays eligible."""
    old = OLD.replace("        return work()", '        raise ValueError("bad")')
    new = OLD.replace("        return work()", '        raise ValueError("bad")  # a reason')
    diff = one_hunk(3, 3, '        raise ValueError("bad")', '        raise ValueError("bad")  # a reason')
    assert patch.string_rows(old) == set()
    assert patch.line_facts(old)[3] == patch.Line(None, True, False)
    assert patch.added_lines(diff, reader(old, new)) == {}


def test_a_file_that_will_not_parse_is_refused() -> None:
    """Fail closed the same way a file that will not tokenize is: every added line counts."""
    old = 'def handler():\n    return 1\n'
    new = 'def handler(:\n    return 1  # a reason\n'
    assert patch.string_rows(new) is None
    assert patch.line_facts(new) is None
    diff = one_hunk(2, 2, "    return 1", "    return 1  # a reason")
    assert patch.added_lines(diff, reader(old, new)) == {DEMO: {2}}
