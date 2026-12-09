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


def test_the_sandbox_binds_usr_so_a_tool_cannot_ask_for_another_interpreter(runner, monkeypatch) -> None:
    """The interpreter a tool runs is a path the sandbox has to hold.

    bwrap binds SYSTEM_BINDS and nothing else from the host, so an argv path outside them cannot be exec'd at all: the
    tool fails in a few milliseconds with exit 1 and no output. `{runtime_python}` resolves to `sys.executable`, which
    is the runner's own interpreter - under `/opt/hostedtoolcache` on a CI runner and inside a virtualenv on a
    developer's machine. A shipped tool that asked for it made every scan in the suite come back partial.
    """
    monkeypatch.setattr(runner.sys, "executable", "/opt/hostedtoolcache/Python/3.12.16/x64/bin/python3")
    cmd = runner.bwrap_command({"env": {}}, {"argv": ["{runtime_python}", "/work/checks/internal_checks.py"]},
                               Path("/src"), None, Path("/out"), None, [], {}, None, None)
    binds = [cmd[i + 2] for i, token in enumerate(cmd) if token == "--ro-bind"]
    assert "/usr" in binds
    assert not any("/opt/hostedtoolcache".startswith(bind) for bind in binds)


def test_every_shipped_tool_runs_a_program_the_bwrap_sandbox_binds(runner) -> None:
    """A tool definition is shared by both backends, so its argv has to work under bwrap, the default one.

    Podman resolves `{runtime_python}` to the interpreter inside the image, which is a path the image holds. bwrap
    resolves it to the host's, which it does not. Until a definition can name a different interpreter per backend, no
    shipped tool may ask for it, and this is the check that keeps a future one from doing so quietly.
    """
    import json

    tools = sorted((RUNNER.parents[2] / "catalog" / "tools").glob("*.json"))
    assert tools, "no tool definitions were found; the path to catalog/tools is wrong"
    for path in tools:
        definition = json.loads(path.read_text(encoding="utf-8"))
        assert "{runtime_python}" not in definition["argv"], (
            f"{path.name} asks for the host interpreter, which the bwrap sandbox does not bind")
