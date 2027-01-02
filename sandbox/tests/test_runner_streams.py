"""Pipe accounting and process-group teardown on Linux, independent of installed tool images."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("runner", Path(__file__).resolve().parents[1] / "runner" / "runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def launch(code: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)


def test_diagnostics_preserve_prefix_and_tail_across_reads():
    stream = runner._Diagnostics()
    for block in (b" " * 65536, b"   bw", b"rap:", b"detail" * 4096):
        stream.add(block)
    assert stream.prefix == b"bwrap:"
    assert stream.tail == (b"detail" * 4096)[-2000:]


def test_both_pipes_are_drained_without_retaining_the_entire_log():
    with launch("""
import os
for i in range(128):
    os.write(1, b'x' * 65536)
    os.write(2, b'y' * 65536)
""") as proc:
        status, stdout, stderr = runner._capture(proc, 15, lambda: False)
        assert status == "ok"
        assert stdout.count == stderr.count == 128 * 65536
        assert stdout.tail == b"x" * 2000
        assert stderr.tail == b"y" * 2000
        assert stdout.prefix == b"xxxxxx" and stderr.prefix == b"yyyyyy"


@pytest.mark.parametrize("cancel", [True, False])
def test_the_deadline_and_cancellation_still_apply_after_the_pipes_close(cancel):
    start = time.monotonic()
    with launch("import os, time; os.close(1); os.close(2); time.sleep(60)") as proc:
        status, _, _ = runner._capture(proc, 1, lambda: cancel and time.monotonic() - start > 0.2)
        # A stop kills the tool's process group, so the reply says "killed" - the vocabulary already has that word
        # and the run is still recorded as cancelled by the dispatcher, which asks the stop before the status.
        assert status == ("killed" if cancel else "timeout")
        assert proc.wait(timeout=2) < 0
        with pytest.raises(ProcessLookupError):
            os.killpg(proc.pid, 0)


@pytest.mark.parametrize("backend", ["bwrap", "podman"])
def test_cancel_stops_the_registered_session_and_removes_only_its_own_container(monkeypatch, tmp_path, backend):
    """Stand in for both clients but use a real session, pipes, PID, signal and wait."""
    marker = tmp_path / "started"
    removed = []
    monkeypatch.setenv("TRACEX_ANALYZER_BACKEND", backend)
    monkeypatch.setenv("TRACEX_ANALYZER_IMAGE", "probe")
    monkeypatch.setattr(runner.shutil, "which", lambda name: name)
    monkeypatch.setattr(runner, "_remove_container", removed.append)

    def command(*args):
        body = "import os,time,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(10)"
        return [sys.executable, "-c", body, str(marker)]

    monkeypatch.setattr(runner, f"{backend}_command", command)
    request = {"profile": "static-offline", "tool_id": "isolation-probe",
               "tool_dir": str(Path(__file__).parent / "tool-definitions"),
               "source_dir": str(tmp_path), "output_dir": str(tmp_path)}
    reply = runner.run(request, cancelled=lambda: marker.exists() and marker.stat().st_size > 0)
    assert reply["status"] == "killed"  # killed by the stop; the dispatcher records the run as cancelled
    assert removed == ([reply["container"]] if backend == "podman" else [])
    with pytest.raises(ProcessLookupError):
        os.killpg(int(marker.read_text()), 0)
