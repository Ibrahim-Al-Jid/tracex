"""The live-check recorder: what it keeps, what it removes, and where it refuses to write."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("record_live_check", REPO / "scripts" / "record_live_check.py")
recorder = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(recorder)  # type: ignore[union-attr]

PYTHON = sys.executable


def test_a_key_shaped_string_never_reaches_the_record(tmp_path: Path) -> None:
    path, code = recorder.record(
        "openrouter-live", [PYTHON, "-c", "print('key=sk-' + 'a' * 24)"], root=tmp_path,
    )
    text = path.read_text()
    assert code == 0
    assert "sk-aaaa" not in text
    assert "[redacted:openai-key]" in text
    assert path.name.endswith("-openrouter-live.md") and path.parent == tmp_path


def test_the_record_carries_the_command_the_exit_code_and_the_output(tmp_path: Path) -> None:
    path, code = recorder.record("catalogue", [PYTHON, "-c", "print('4 passed')"], root=tmp_path)
    text = path.read_text()
    assert code == 0
    assert "4 passed" in text
    assert "Exit code: 0" in text
    assert "## Output" in text
    assert str(PYTHON) in text  # the command itself is part of the evidence


def test_a_failing_check_is_recorded_and_its_exit_code_is_returned(tmp_path: Path) -> None:
    path, code = recorder.record(
        "aws-live", [PYTHON, "-c", "import sys; print('no credentials'); sys.exit(3)"], root=tmp_path,
    )
    text = path.read_text()
    assert code == 3
    assert "Exit code: 3" in text and "no credentials" in text


def test_a_name_that_is_not_a_slug_is_refused_before_anything_runs(tmp_path: Path) -> None:
    for name in ("../escape", "OpenRouter", "with space", ""):
        with pytest.raises(ValueError):
            recorder.record(name, [PYTHON, "-c", "print(1)"], root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_command_line_writes_under_the_root_it_is_given(tmp_path: Path) -> None:
    code = recorder.main(["--name", "gateway", "--root", str(tmp_path), "--", PYTHON, "-c", "print('ok')"])
    assert code == 0
    assert [path.name.split("-", 3)[-1] for path in tmp_path.glob("*-gateway.md")] == ["gateway.md"]
