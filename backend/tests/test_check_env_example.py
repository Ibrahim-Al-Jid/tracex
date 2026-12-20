"""scripts/check_env_example.py fails when `.env.example` and `Settings` disagree in either direction.

The check exists because the file's own first line said every setting appeared in it and six did not: two worker settings
an operator could not discover, and four test-only switches the claim did not carve out. A one-directional check would
have caught the six and still let a name that is not a setting sit there, so both directions are tested, along with the
two things the file relies on: a commented-out name counts as present, and the one name that is not a `Settings` field
because a compose service reads it is accepted.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_env_example", ROOT / "scripts" / "check_env_example.py")
assert spec and spec.loader
env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(env)

SETTINGS = """\
class Settings:
    database_url: str = "postgresql://localhost/tracex"
    tool_cache_enabled: bool = True
"""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A tree with two settings and an example file that names both."""
    core = tmp_path / "backend" / "src" / "tracex" / "core"
    core.mkdir(parents=True)
    (core / "settings.py").write_text(SETTINGS)
    (tmp_path / ".env.example").write_text("TRACEX_DATABASE_URL=\nTRACEX_TOOL_CACHE_ENABLED=\n")
    return tmp_path


def run(tree: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = env.main(["--root", str(tree)])
    return code, capsys.readouterr().out


def test_the_file_and_the_class_agree(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(tree, capsys)
    assert code == 0
    assert "2 setting(s)" in out


def test_a_setting_missing_from_the_file_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tree / ".env.example").write_text("TRACEX_DATABASE_URL=\n")
    code, out = run(tree, capsys)
    assert code == 1
    assert "missing from .env.example: TRACEX_TOOL_CACHE_ENABLED" in out


def test_a_name_that_is_not_a_setting_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tree / ".env.example").write_text("TRACEX_DATABASE_URL=\nTRACEX_TOOL_CACHE_ENABLED=\nTRACEX_INVENTED=\n")
    code, out = run(tree, capsys)
    assert code == 1
    assert "not a setting in backend/src/tracex/core/settings.py: TRACEX_INVENTED" in out


def test_a_commented_out_name_counts_as_present(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tree / ".env.example").write_text("TRACEX_DATABASE_URL=\n# TRACEX_TOOL_CACHE_ENABLED=true\n")
    code, _ = run(tree, capsys)
    assert code == 0


def test_a_name_another_service_reads_is_accepted(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tree / ".env.example").write_text(
        "TRACEX_DATABASE_URL=\nTRACEX_TOOL_CACHE_ENABLED=\n# TRACEX_MAINTENANCE_INTERVAL_SECONDS=900\n"
    )
    code, _ = run(tree, capsys)
    assert code == 0


def test_this_tree_passes(capsys: pytest.CaptureFixture[str]) -> None:
    code = env.main(["--root", str(ROOT)])
    capsys.readouterr()
    assert code == 0
