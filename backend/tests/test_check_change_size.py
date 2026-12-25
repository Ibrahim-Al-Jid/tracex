"""scripts/check_change_size.py stops a pull request that stages far more than it should."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_change_size", ROOT / "scripts" / "check_change_size.py")
assert spec and spec.loader
size = importlib.util.module_from_spec(spec)
spec.loader.exec_module(size)


def _git(cwd: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=env)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "keep.txt").write_text("keep\n")
    (tmp_path / "gone.txt").write_text("gone\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "change")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _commit_all(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")


def test_a_small_change_passes_and_a_deletion_does_not_count(repo: Path) -> None:
    (repo / "new.txt").write_text("new\n")
    (repo / "gone.txt").unlink()
    _commit_all(repo)
    assert size.added_files("main", "HEAD") == [("new.txt", 4)]
    assert size.main(["main"]) == 0


def test_a_stray_directory_of_many_files_is_refused(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stray = repo / "evaluation" / "datasets"
    stray.mkdir(parents=True)
    for i in range(size.MAX_FILES_ADDED + 1):
        (stray / f"f{i}.txt").write_text("x\n")
    _commit_all(repo)
    monkeypatch.delenv("ALLOW_LARGE_CHANGE", raising=False)
    assert size.main(["main"]) == 1


def test_one_huge_file_is_refused_and_the_label_allows_it(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "big.bin").write_bytes(b"0" * (size.MAX_BYTES_ADDED + 1))
    _commit_all(repo)
    monkeypatch.delenv("ALLOW_LARGE_CHANGE", raising=False)
    assert size.main(["main"]) == 1
    monkeypatch.setenv("ALLOW_LARGE_CHANGE", "1")
    assert size.main(["main"]) == 0


def test_the_limits_are_on_added_files_only() -> None:
    assert size.check([("a", 1)] * 3, max_files=3, max_bytes=10) == []
    assert size.check([("a", 1)] * 4, max_files=3, max_bytes=10) != []
    assert size.check([("a", 11)], max_files=3, max_bytes=10) != []


def test_a_push_with_no_base_measures_from_the_head_parent(repo: Path) -> None:
    (repo / "new.txt").write_text("new\n")
    _commit_all(repo)
    parent = subprocess.run(["git", "rev-parse", "HEAD^"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    assert size.resolve_base("", "HEAD") == parent
    assert size.resolve_base("0" * 40, "HEAD") == parent
    assert size.main(["0" * 40, "HEAD"]) == 0


def test_a_head_with_no_parent_is_an_explained_skip(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert size.resolve_base("0" * 40, "HEAD") is None
    assert size.main(["0" * 40, "HEAD"]) == 0
    printed = capsys.readouterr().out
    assert "change size skipped" in printed
    assert "not a pass" in printed
