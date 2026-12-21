"""scripts/report_skips.py classifies every skip, prints it, and fails nothing except a required summary it cannot write within the cap."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "report_skips", Path(__file__).resolve().parents[2] / "scripts" / "report_skips.py")
assert SPEC and SPEC.loader
report_skips = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report_skips)

CHECK_SPEC = importlib.util.spec_from_file_location(
    "check_skips_for_comparison", Path(__file__).resolve().parents[2] / "scripts" / "check_skips.py")
assert CHECK_SPEC and CHECK_SPEC.loader
check_skips = importlib.util.module_from_spec(CHECK_SPEC)
CHECK_SPEC.loader.exec_module(check_skips)


def _write(directory: Path, text: str, name: str = "skipped.txt") -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def _count(out: str, name: str) -> int:
    match = re.search(rf"^{name}\s+(\d+)$", out, re.MULTILINE)
    assert match is not None, f"no {name} row in:\n{out}"
    return int(match.group(1))


def test_each_class_is_recognised() -> None:
    assert report_skips.classify("TRACEX_TEST_OPENAI_API_KEY is not set") == "credential"
    assert report_skips.classify("live GitHub credentials not set") == "credential"
    assert report_skips.classify("requires Linux and a POSIX shell") == "platform"
    assert report_skips.classify("requires Python 3.13") == "version"
    assert report_skips.classify("needs semgrep at /tmp/sg and bubblewrap") == "tool"
    assert report_skips.classify("the fixture server was not reachable in time") == "unexplained"


def test_a_key_and_a_tool_in_one_reason_is_a_credential_skip() -> None:
    # The order the classes are tested in, and the same call scripts/check_skips.py makes.
    reason = "needs a TRACEX_TEST_<PROVIDER>_API_KEY, semgrep at the analyzer tool root and bubblewrap"
    assert report_skips.classify(reason) == "credential"


def test_the_count_in_brackets_is_the_number_of_tests(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "SKIPPED [3] tests/a.py:1: OPENAI_API_KEY is not set\n"
                     "SKIPPED [2] tests/b.py:2: needs semgrep at /tmp/sg\n")
    assert report_skips.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert _count(out, "credential") == 3
    assert _count(out, "tool") == 2
    assert _count(out, "total") == 5


def test_a_reason_nothing_matches_stays_unexplained_and_prints_its_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reason = "the fixture server was not reachable in time"
    _write(tmp_path, f"SKIPPED [1] tests/test_odd.py:5: {reason}\n")
    assert report_skips.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert _count(out, "unexplained") == 1
    assert f"tests/test_odd.py:5: {reason}" in out


def test_a_line_that_is_not_a_skip_is_counted_and_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "SKIPPED [1] tests/a.py:1: live GitHub credentials not set\nsomething else entirely\n")
    assert report_skips.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1 line(s) that were not SKIPPED lines" in out
    assert "something else entirely" in out


def test_a_shard_that_skipped_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "")
    assert report_skips.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert _count(out, "total") == 0
    assert "no test was skipped in the files that were read." in out


def test_a_directory_with_no_artifacts_in_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert report_skips.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "a directory with no *.txt anywhere in it" in out
    assert _count(out, "total") == 0


def test_a_path_that_does_not_exist_is_a_note_and_not_a_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert report_skips.main([str(tmp_path / "no-such-dir")]) == 0
    out = capsys.readouterr().out
    assert "no such file or directory" in out
    assert _count(out, "total") == 0


def test_the_job_summary_gets_the_table_and_the_unexplained_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path, "SKIPPED [4] tests/a.py:1: needs semgrep at /tmp/sg\n"
                     "SKIPPED [1] tests/b.py:2: something nobody has classified yet\n")
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert report_skips.main([str(tmp_path / "skipped.txt")]) == 0
    text = summary.read_text(encoding="utf-8")
    assert "| tool | 4 |" in text
    assert "| unexplained | 1 |" in text
    assert "`tests/b.py:2`: something nobody has classified yet" in text


def _shard(root: Path, number: int, text: str) -> None:
    directory = root / f"shard-ids-{number}"
    directory.mkdir()
    _write(directory, text)


SKIP = "SKIPPED [1] tests/a.py:1: needs semgrep at /tmp/sg\n"


def test_three_of_four_shard_lists_names_the_missing_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for number in (1, 2, 4):
        _shard(tmp_path, number, SKIP)
    assert report_skips.main(["--expect", "4", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "3 of 4 shard list(s) (missing: 3)" in out
    assert _count(out, "tool") == 3


def test_four_of_four_says_nothing_is_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for number in (1, 2, 3, 4):
        _shard(tmp_path, number, SKIP)
    assert report_skips.main(["--expect", "4", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "4 of 4 shard list(s)" in out
    assert "missing" not in out


def test_without_expect_the_count_is_not_claimed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _shard(tmp_path, 1, SKIP)
    assert report_skips.main([str(tmp_path)]) == 0
    assert "count not checked (no --expect)" in capsys.readouterr().out


def test_the_shard_count_is_in_the_summary_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in (1, 2, 4):
        _shard(tmp_path, number, SKIP)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert report_skips.main(["--expect=4", str(tmp_path)]) == 0
    text = summary.read_text(encoding="utf-8")
    assert "| Skip lists | 3 of 4 shard list(s) (missing: 3) |" in text


def test_a_bad_expect_value_is_a_note_and_not_a_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _shard(tmp_path, 1, SKIP)
    assert report_skips.main(["--expect", "four", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "--expect needs a number" in out
    assert _count(out, "total") == 1


# The 15 distinct reasons behind the 23 skips of the 9 December 2026 green run (docs/testing/skip-guards.md).
GREEN_RUN_REASONS = [
    "TRACEX_TEST_OPENROUTER_API_KEY is not set",
    "TRACEX_TEST_OPENAI_API_KEY is not set",
    "TRACEX_TEST_GEMINI_API_KEY is not set",
    "TRACEX_TEST_ANTHROPIC_API_KEY is not set",
    "TRACEX_TEST_<PROVIDER>_API_KEY is not set",
    "live GitHub credentials not set",
    "needs TRACEX_LIVE_GITHUB_APP_ID, TRACEX_LIVE_GITHUB_INSTALLATION_ID and TRACEX_LIVE_GITHUB_KEY_FILE",
    "TRACEX_TEST_AWS_SECRET_PREFIX is not set",
]


def test_the_report_and_the_gate_classify_every_reason_the_same_way() -> None:
    # The gate reads report_skips.classify, so there is nothing left for the two to disagree about. This used to pin one
    # known difference: the gate kept its own pattern list and did not match the TRACEX_LIVE_* wording, so it filed that
    # credential skip under "other" while the report called it a credential. If a second list ever comes back, or a
    # pattern is edited in one place only, this fails and names the reason.
    differing = {r: (report_skips.classify(r), check_skips.classify(r))
                 for r in GREEN_RUN_REASONS
                 if report_skips.classify(r) != check_skips.classify(r)}
    assert differing == {}
    assert check_skips.classify(
        "needs TRACEX_LIVE_GITHUB_APP_ID, TRACEX_LIVE_GITHUB_INSTALLATION_ID and TRACEX_LIVE_GITHUB_KEY_FILE"
    ) == "credential"


def _tool(root: Path, number: int, text: str) -> None:
    directory = root / f"tool-skips-{number}"
    directory.mkdir()
    _write(directory, text)


def test_a_tool_parts_skip_list_is_read_and_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for number in (1, 2, 3, 4):
        _shard(tmp_path, number, SKIP)
    _tool(tmp_path, 1, "SKIPPED [2] tests/test_live.py:9: TRACEX_TEST_OPENAI_API_KEY is not set\n")
    _tool(tmp_path, 2, "SKIPPED [1] tests/test_live.py:20: TRACEX_TEST_ANTHROPIC_API_KEY is not set\n")
    _tool(tmp_path, 3, "")
    assert report_skips.main(["--expect", "4", "--expect-tool", "3", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "4 of 4 shard list(s); 3 of 3 tool list(s)" in out
    assert _count(out, "credential") == 3


def test_a_tool_part_that_uploaded_nothing_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for number in (1, 2, 3, 4):
        _shard(tmp_path, number, SKIP)
    _tool(tmp_path, 1, "SKIPPED [1] tests/test_live.py:9: TRACEX_TEST_OPENAI_API_KEY is not set\n")
    _tool(tmp_path, 2, "")
    assert report_skips.main(["--expect", "4", "--expect-tool", "3", str(tmp_path)]) == 0
    assert "2 of 3 tool list(s) (missing: tool part 3)" in capsys.readouterr().out


def test_shard_lists_alone_say_nothing_about_tool_lists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for number in (1, 2, 3, 4):
        _shard(tmp_path, number, SKIP)
    assert report_skips.main(["--expect", "4", str(tmp_path)]) == 0
    assert "tool list" not in capsys.readouterr().out
