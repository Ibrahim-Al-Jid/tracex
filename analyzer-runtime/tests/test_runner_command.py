"""The sandbox command line, checked without a sandbox.

bubblewrap's `--size` sets the size of the NEXT tmpfs, so `--tmpfs /tmp --size N` sizes nothing and, on a version
that has the option, makes bwrap refuse the whole command line. That cost a CI run, so the order is pinned here where
it needs no bubblewrap at all.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "runner" / "runner.py"


@pytest.fixture(scope="module")
def runner():
    spec = importlib.util.spec_from_file_location("tracex_analyzer_runner", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bwrap(runner, limits: dict | None = None) -> list[str]:
    return runner.bwrap_command({"env": {}}, {"argv": ["/usr/bin/true"]}, Path("/src"), None, Path("/out"), None,
                                [], {}, None, limits)


def test_the_size_flag_sits_before_the_tmpfs_it_sizes(runner, monkeypatch) -> None:
    monkeypatch.setattr(runner, "bwrap_can_size_a_tmpfs", lambda: True)
    cmd = _bwrap(runner, {"scratch_bytes": 1048576})
    first = cmd.index("--size")
    assert cmd[first:first + 4] == ["--size", "1048576", "--tmpfs", "/tmp"]
    second = cmd.index("--size", first + 1)
    assert cmd[second:second + 4] == ["--size", "1048576", "--tmpfs", "/home"]
    assert cmd.count("--size") == 2  # one per mount, none left over at the end


def test_no_size_flag_when_the_backend_cannot_apply_it(runner, monkeypatch) -> None:
    monkeypatch.setattr(runner, "bwrap_can_size_a_tmpfs", lambda: False)
    cmd = _bwrap(runner, {"scratch_bytes": 1048576})
    assert "--size" not in cmd
    assert cmd[cmd.index("--tmpfs"):cmd.index("--tmpfs") + 2] == ["--tmpfs", "/tmp"]


def test_the_podman_tmpfs_carries_the_same_cap(runner) -> None:
    cmd = runner.podman_command({"env": {}}, {"argv": ["/usr/bin/true"]}, Path("/src"), None, Path("/out"),
                                "image:tag", "tracex-test", [], {}, {"scratch_bytes": 1048576}, None, None)
    assert "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=1048576" in cmd
    assert "--tmpfs=/home:rw,exec,nosuid,nodev,size=1048576" in cmd
