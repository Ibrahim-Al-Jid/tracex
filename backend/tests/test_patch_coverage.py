"""The patch-coverage decision: the lines a change adds, and only those.

The measurement itself needs the test shards' coverage files, which a CI run produces. What is tested here is what the
gate does with them: which lines of a diff count, which files are measured, and when the share is under the floor.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from tracex.core.limits import repo_root

REPO = repo_root()
_SPEC = importlib.util.spec_from_file_location("patch_coverage", REPO / "scripts" / "patch_coverage.py")
patch = importlib.util.module_from_spec(_SPEC)  # type: ignore[arg-type]
_SPEC.loader.exec_module(patch)  # type: ignore[union-attr]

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


def coverage(executed: list[int], missing: list[int], path: str = "src/tracex/demo.py") -> dict:
    return {"files": {path: {"executed_lines": executed, "missing_lines": missing}}}


def test_only_the_added_lines_are_counted_and_they_are_the_ones_the_diff_marks() -> None:
    files = patch.added_lines(DIFF)
    assert files["backend/src/tracex/demo.py"] == {11, 12, 45}
    assert files["backend/tests/test_demo.py"] == {2}


def test_a_test_or_a_migration_is_not_what_this_measures() -> None:
    files = patch.measured(patch.added_lines(DIFF))
    assert list(files) == ["backend/src/tracex/demo.py"]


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
    monkeypatch.setattr(patch, "measured", lambda files, roots=patch.MEASURED: {"backend/src/tracex/demo.py": {11, 12, 45}})
    monkeypatch.setattr(patch.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": DIFF})())
    assert patch.main(["--coverage-json", str(coverage_file)]) == 1
    coverage_file.write_text(json.dumps(coverage([11, 12, 45], [])), encoding="utf-8")
    assert patch.main(["--coverage-json", str(coverage_file)]) == 0
