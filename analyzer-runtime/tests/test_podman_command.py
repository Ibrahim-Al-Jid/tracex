"""The Podman backend's command line and its refusals, checked without Podman (it is not needed to read the
argument list). That the command actually isolates is shown by test_isolation.py on a host with Podman."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runner", REPO / "analyzer-runtime" / "runner" / "runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

PROFILE = {"id": "static-offline", "env": {"HOME": "/tmp", "PATH": "/usr/bin:/bin"}}
TOOL = {"id": "semgrep", "argv": ["{tool_root}/bin/semgrep", "scan", "--config", "/work/rules", "{targets}"]}
LIMITS = {"wall_seconds": 120, "cpu_seconds": 120, "memory_bytes": 8589934592, "max_processes": 256,
          "max_open_files": 512, "max_file_bytes": 67108864}


def build(**kw):
    args = dict(profile=PROFILE, tool=TOOL, src=Path("/s"), rules=Path("/r"), out=Path("/o"), image="img:1",
                name="tracex-x", extra_ro=[], extra_args={}, limits=LIMITS, image_tool_root="/opt/sg", targets=["a.js"])
    args.update(kw)
    return runner.podman_command(**args)


def test_command_isolates_and_binds_only_the_named_directories() -> None:
    cmd = build()
    for flag in ("--network=none", "--read-only", "--cap-drop=all", "--security-opt=no-new-privileges",
                 "--pull=never", "--user=0:0"):
        assert flag in cmd
    assert "--privileged" not in cmd and not any(c.startswith(("--network=host", "--volume=/var/run")) for c in cmd)
    mounts = [cmd[i + 1] for i, c in enumerate(cmd) if c == "-v"]
    assert mounts == ["/s:/work/src:ro", "/o:/work/out:rw", "/r:/work/rules:ro"]
    assert cmd[cmd.index("img:1") + 1:] == ["/opt/sg/bin/semgrep", "scan", "--config", "/work/rules", "/work/src/a.js"]


def test_limits_become_flags() -> None:
    cmd = build()
    for flag in ("--memory=8589934592", "--memory-swap=8589934592", "--pids-limit=256", "--ulimit=nproc=256:256",
                 "--ulimit=cpu=120:125", "--ulimit=nofile=512:512", "--ulimit=fsize=67108864:67108864",
                 "--ulimit=core=0:0", "--timeout=125"):
        assert flag in cmd


def test_environment_comes_only_from_the_profile() -> None:
    cmd = build()
    envs = [cmd[i + 1] for i, c in enumerate(cmd) if c == "--env"]
    assert sorted(envs) == ["HOME=/tmp", "PATH=/usr/bin:/bin"]
    assert "--env-host" not in cmd


def test_unresolved_placeholder_is_refused() -> None:
    with pytest.raises(runner.RunnerError):
        build(tool={"id": "t", "argv": ["{nope}"]})


@pytest.mark.parametrize("returncode,expected", [
    (0, None), (3, "failed"), (-9, "killed"), (124, "timeout"), (125, "sandbox_failed"),
    (126, "sandbox_failed"), (127, "sandbox_failed"),
])
def test_a_podman_exit_code_becomes_the_status_it_means(returncode, expected) -> None:
    """Podman's own timeout (124) is a timeout and its own failure (125) is the sandbox, not the tool."""
    assert runner.exit_status("podman", returncode, nonzero_exit_ok=False, ok_exit_codes={0}) == expected


def test_an_exit_code_a_tool_declares_ok_is_not_a_failure() -> None:
    assert runner.exit_status("bwrap", 2, nonzero_exit_ok=False, ok_exit_codes={0, 2}) is None
    assert runner.exit_status("bwrap", 3, nonzero_exit_ok=False, ok_exit_codes={0, 2}) == "failed"


def test_podman_timeout_codes_are_only_read_that_way_for_podman() -> None:
    assert runner.exit_status("bwrap", 124, nonzero_exit_ok=False, ok_exit_codes={0}) == "failed"
    assert runner.exit_status("bwrap", 125, nonzero_exit_ok=False, ok_exit_codes={0}) == "failed"


def run_with(monkeypatch, tmp_path, backend, image=None):
    monkeypatch.setenv("TRACEX_ANALYZER_BACKEND", backend)
    if image is None:
        monkeypatch.delenv("TRACEX_ANALYZER_IMAGE", raising=False)
    else:
        monkeypatch.setenv("TRACEX_ANALYZER_IMAGE", image)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "out").mkdir(exist_ok=True)
    return runner.run({"profile": "static-offline", "tool_id": "isolation-probe",
                       "tool_dir": str(REPO / "analyzer-runtime/tests/tool-definitions"),
                       "source_dir": str(tmp_path / "src"), "output_dir": str(tmp_path / "out")})


def test_unknown_backend_is_refused(monkeypatch, tmp_path) -> None:
    with pytest.raises(runner.RunnerError, match="TRACEX_ANALYZER_BACKEND"):
        run_with(monkeypatch, tmp_path, "docker")


def test_podman_needs_a_named_image(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(runner.shutil, "which", lambda name: "/usr/bin/" + name)
    for bad in (None, "", "--privileged", "img with space", "x;id"):
        with pytest.raises(runner.RunnerError, match="TRACEX_ANALYZER_IMAGE"):
            run_with(monkeypatch, tmp_path, "podman", bad)


def test_missing_podman_is_a_rejection_not_a_fallback(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    with pytest.raises(runner.RunnerError, match="podman is not installed"):
        run_with(monkeypatch, tmp_path, "podman", "img:1")


def test_the_request_cannot_choose_the_backend(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("TRACEX_ANALYZER_BACKEND", "podman")
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    req = {"backend": "bwrap", "profile": "static-offline", "tool_id": "isolation-probe",
           "tool_dir": str(REPO / "analyzer-runtime/tests/tool-definitions"),
           "source_dir": str(tmp_path), "output_dir": str(tmp_path)}
    with pytest.raises(runner.RunnerError, match="podman"):
        runner.run(req)
    assert json.dumps(req)  # the key is ignored, not an error


def test_podman_own_timer_sits_past_the_client_deadline() -> None:
    """The client's clock decides when a run timed out, so Podman's own timer cannot end the run first.

    With the two equal, Podman's timer starts before the container does and can fire a little early, ending the run
    with Podman's exit code instead of the client's timeout: the flaky case this pins.
    """
    for wall in (1, 2, 120, 900):
        cmd = build(limits={**LIMITS, "wall_seconds": wall})
        timers = [arg for arg in cmd if arg.startswith("--timeout=")]
        assert len(timers) == 1, cmd
        assert int(timers[0].split("=", 1)[1]) > wall, cmd


def test_a_removal_that_fails_is_reported(monkeypatch, caplog) -> None:
    """A container that survives its removal holds its name; the next run with that name would collide."""
    class Done:
        returncode = 1
        stderr = b"Error: container state improper"

    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: Done())
    with caplog.at_level("WARNING", logger="tracex.analyzer.runner"):
        runner._remove_container("tracex-x")
    assert "tracex-x" in caplog.text and "exited 1" in caplog.text


def test_a_removal_that_times_out_is_reported(monkeypatch, caplog) -> None:
    import subprocess

    def boom(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="podman rm", timeout=30)

    monkeypatch.setattr(runner.subprocess, "run", boom)
    with caplog.at_level("WARNING", logger="tracex.analyzer.runner"):
        runner._remove_container("tracex-y")
    assert "tracex-y" in caplog.text and "30s" in caplog.text
