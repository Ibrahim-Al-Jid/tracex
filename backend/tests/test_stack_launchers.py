"""Exercise the real entrypoints in a copy. Docker is a recorder, including on the deletion path."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "local stack"
    project.mkdir()
    for name in ("start.sh", "stop.sh", "start.ps1", "stop.ps1"):
        shutil.copyfile(ROOT / name, project / name)
    # Windows PowerShell resolves the .cmd shim. POSIX shells resolve the executable.
    fake = tmp_path / "docker"
    fake.write_text('#!/bin/sh\necho "$*" >> docker.calls\n[ "$*" != "$FAIL_AT" ]\n')
    fake.chmod(0o700)
    (tmp_path / "docker.cmd").write_text('@echo off\necho %*>>docker.calls\nif "%*"=="%FAIL_AT%" exit /b 1\nexit /b 0\n')
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("TRACEX_SESSION_SECRET", raising=False)
    return project


@pytest.mark.parametrize("shell", ["pwsh"] if os.name == "nt" else ["sh"])
def test_lifecycle(stack: Path, shell: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert shutil.which(shell), f"install {shell} to exercise the native launchers"
    # Do not let an installed Docker client act on a real project if the test double is missing.
    assert Path(shutil.which("docker") or "").parent.resolve() == stack.parent.resolve()
    command = [shell] if shell == "sh" else [shell, "-NoProfile", "-File"]
    extension = ".sh" if shell == "sh" else ".ps1"
    wipe = "--delete-data" if shell == "sh" else "-DeleteData"
    log = stack / "docker.calls"

    def run(action: str, *args: str, answer: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run([*command, str(stack / (action + extension)), *args], input=answer, cwd=stack.parent,
                              text=True, capture_output=True, timeout=30, check=False)

    assert run("start").returncode == 0
    env = stack / ".env"
    first = env.read_bytes()
    assert first.startswith(b"TRACEX_SESSION_SECRET=") and len(first.strip().split(b"=")[1]) == 64
    if shell == "sh":
        assert env.stat().st_mode & 0o077 == 0
    assert run("start").returncode == 0 and env.read_bytes() == first
    assert run("stop").returncode == 0
    assert "compose down --remove-orphans" in log.read_text()
    before = log.read_text().count("compose down")
    for args, answer in [((wipe,), "delete\n"), ((wipe,), ""), ((wipe, "unexpected"), "DELETE\n"), (("--unknown",), "")]:
        assert run("stop", *args, answer=answer).returncode != 0
    assert log.read_text().count("compose down") == before
    assert run("stop", wipe, answer="DELETE\n").returncode == 0
    assert log.read_text().count("--volumes") == 1
    assert env.read_bytes() == first
    monkeypatch.setenv("FAIL_AT", "compose up --build --detach --wait")
    assert run("start").returncode != 0
    monkeypatch.setenv("FAIL_AT", "compose down --remove-orphans")
    assert run("stop").returncode != 0
    monkeypatch.setenv("FAIL_AT", "compose version")
    env.unlink()
    assert run("start").returncode != 0 and not env.exists()
