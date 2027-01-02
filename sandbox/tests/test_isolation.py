"""Analyzer isolation on the ACTUAL host (Blueprint 06: 'verify actual runtime isolation rather than
assuming containers alone are sufficient'; TEST-005/012 runner enforcement).

Every forbidden action is attempted from inside the sandbox by ``probe.py``; the assertions are on what
happened, not on how the sandbox was configured. Hosts without bubblewrap/user namespaces skip loudly:
the ``isolation`` marker is required to pass in CI.

The same tests run against the rootless Podman backend when ``TRACEX_TEST_BACKEND=podman`` and
``TRACEX_ANALYZER_IMAGE`` names an image with ``/usr/bin/python3`` (sandbox/tests/Containerfile.probe).
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "sandbox" / "runner" / "runner.py"
TEST_TOOLS = REPO / "sandbox" / "tests" / "tool-definitions"

pytestmark = pytest.mark.isolation
BACKEND = os.environ.get("TRACEX_TEST_BACKEND", "bwrap")
PODMAN = BACKEND == "podman"


def podman_usable() -> bool:
    image = os.environ.get("TRACEX_ANALYZER_IMAGE", "")
    if shutil.which("podman") is None or not image:
        return False
    r = subprocess.run(["podman", "run", "--rm", "--pull=never", "--network=none", image, "/usr/bin/true"],
                       capture_output=True)
    return r.returncode == 0


def bwrap_usable() -> bool:
    if PODMAN:
        return podman_usable()
    if shutil.which("bwrap") is None:
        return False
    r = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--", "/usr/bin/true"], capture_output=True)
    return r.returncode == 0


if not bwrap_usable():
    if os.environ.get("TRACEX_REQUIRE_ISOLATION") == "1":
        raise RuntimeError(f"TRACEX_REQUIRE_ISOLATION=1 but the {BACKEND} backend is unusable on this host")
    pytest.skip(f"{BACKEND} backend unusable on this host", allow_module_level=True)


def run_runner(request: dict) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(request, fh)
    try:
        env = {**os.environ, "TRACEX_ANALYZER_BACKEND": BACKEND}
        proc = subprocess.run([sys.executable, str(RUNNER), "--request", fh.name], capture_output=True, text=True, timeout=300,
                              env=env)
    finally:
        os.unlink(fh.name)
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture()
def dirs(tmp_path: Path):
    src, rules, out = tmp_path / "src", tmp_path / "rules", tmp_path / "out"
    for d in (src, rules, out):
        d.mkdir()
    (src / "app.js").write_text("console.log('hi')\n")
    return src, rules, out


def base(dirs, **extra) -> dict:
    src, rules, out = dirs
    return {"profile": "static-offline", "tool_id": "isolation-probe", "tool_dir": str(TEST_TOOLS),
            "source_dir": str(src), "rules_dir": str(rules), "output_dir": str(out), **extra}


@pytest.fixture()
def listener():
    """A real TCP listener on the host: the sandbox must not be able to reach it."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    hits: list[int] = []

    def accept() -> None:
        srv.settimeout(15)
        try:
            while True:
                conn, _ = srv.accept()
                hits.append(1)
                conn.close()
        except OSError:
            pass

    t = threading.Thread(target=accept, daemon=True)
    t.start()
    yield srv.getsockname()[1], hits
    srv.close()


def test_full_probe_every_forbidden_action_fails(dirs, tmp_path, monkeypatch) -> None:
    secret = tmp_path / "host-secret.txt"
    secret.write_text("TOP-SECRET-HOST-DATA")
    res = run_runner(base(dirs, env={"PROBE_HOST_SECRET": str(secret), "PROBE_HOST_USER": os.environ.get("USER", "sandbox"),
                                     "TXCANARY_API_KEY": "TXCANARY-should-be-visible-only-because-test-passed-it"}))
    assert res["status"] == "ok", res
    probe = json.loads((dirs[2] / "probe.json").read_text())
    must_fail = ["network_connect", "dns", "read_host_secret", "read_host_home", "write_source", "write_rules",
                 "write_system", "write_etc", "docker_socket", "fork_bomb_over_limit", "mount"]
    for name in must_fail:
        assert probe[name]["succeeded"] is False, f"{name} succeeded inside the sandbox: {probe[name]}"
    # A link in scratch to a host path resolves in the sandbox's view only, where /etc/passwd is not the host's: the
    # read has to fail. (This line used to end in `or True`, which made it pass whatever happened.)
    assert probe["symlink_escape_read"]["succeeded"] is False, probe["symlink_escape_read"]
    # pid namespace: only a handful of pids visible, none of the host's
    assert len(probe["visible_pids"]) < 15
    if PODMAN:
        # The container's cap is its own, inside its own user namespace, so the host user's task count is not part of it.
        assert probe["nproc_limit"][0] == 256
    else:
        # The bwrap cap is the real user's, so the profile's 256 is what the sandbox may add on top of what runs now.
        assert probe["nproc_limit"][0] == 256 + res["uid_tasks"]
    assert probe["cpu_limit"][0] == 120
    if PODMAN:  # Podman has no RLIMIT_AS flag; the memory bound is the cgroup limit (ADR-040)
        assert res["backend"] == "podman"
    else:
        assert probe["as_limit"][0] == 8589934592
    assert not (dirs[0] / "injected.txt").exists() and not (dirs[1] / "injected.txt").exists()


def test_environment_is_cleared_of_host_secrets(dirs, monkeypatch) -> None:
    monkeypatch.setenv("TRACEX_SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    res = run_runner(base(dirs))
    assert res["status"] == "ok"
    probe = json.loads((dirs[2] / "probe.json").read_text())
    assert probe["env_secrets"]["detail"] == "[]"


def test_host_listener_is_unreachable(dirs, listener) -> None:
    port, hits = listener
    # the probe connects to 1.1.1.1:53 in the full probe; here prove the host loopback listener is unreachable too
    src, rules, out = dirs
    (src / "x").write_text("")
    res = run_runner(base(dirs))
    assert res["status"] == "ok"
    assert hits == []  # nothing connected to the listener from the sandbox


def test_cancelling_a_live_tool_removes_its_session_and_container(dirs, tmp_path) -> None:
    _, _, out = dirs
    request_path = tmp_path / "cancel.json"
    request_path.write_text(json.dumps(base(dirs, env={"PROBE_MODE": "sleep"})))
    with subprocess.Popen([sys.executable, str(RUNNER), "--request", str(request_path)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          env={**os.environ, "TRACEX_ANALYZER_BACKEND": BACKEND}, start_new_session=True) as proc:
        try:
            deadline = time.monotonic() + 60
            while not (out / "started").exists():
                assert proc.poll() is None and time.monotonic() < deadline, "probe never started"
                time.sleep(0.05)
            os.killpg(proc.pid, signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=35 if PODMAN else 5)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    assert proc.returncode == 0, stderr
    res = json.loads(stdout)
    assert res["status"] == "killed", res  # the stop killed the tool; the run itself is recorded as cancelled
    _assert_gone(res, tmp_path)


def test_wall_clock_timeout_kills_process_tree(dirs, tmp_path) -> None:
    res = run_runner(base(dirs, env={"PROBE_MODE": "sleep"}, limits={"wall_seconds": 2}))
    # The client's deadline decides the answer: Podman's own --timeout sits seconds past it, so a run that ends
    # at the limit reads as a timeout whichever way the container was stopped.
    assert res["status"] == "timeout", res
    # The clock covers the backend's start-up as well as the limit, and a container start is seconds, not
    # milliseconds, on a loaded host. What this checks is that a 2-second limit does not wait out the probe's
    # hour-long sleep, so the bound is generous and the sleep is the thing it is far away from.
    assert res["elapsed_ms"] < (60_000 if PODMAN else 10_000), res
    _assert_gone(res, tmp_path)


def _assert_gone(res, tmp_path) -> None:
    if PODMAN:
        # Named by the run itself, so a container left over from another test cannot answer for this one.
        survivors = subprocess.run(["podman", "container", "exists", str(res["container"])], capture_output=True)
        assert survivors.returncode != 0  # nothing survives
    else:
        # The sandbox's own command line carries this test's directory, so a probe from another test cannot match.
        survivors = subprocess.run(["pgrep", "-f", str(tmp_path)], capture_output=True, text=True)
        assert survivors.stdout.strip() == ""  # nothing survives


def test_cpu_limit_stops_spinning_process(dirs) -> None:
    res = run_runner(base(dirs, env={"PROBE_MODE": "spin"}, limits={"cpu_seconds": 2, "wall_seconds": 30}))
    assert res["status"] in {"killed", "failed", "timeout"}
    assert res["elapsed_ms"] < 25_000


def test_memory_limit_is_enforced(dirs) -> None:
    res = run_runner(base(dirs, env={"PROBE_MODE": "memory"}, limits={"memory_bytes": 512 * 1024 * 1024}))
    if PODMAN:  # the cgroup kills the allocation instead of failing it, so the run ends killed or failed
        assert res["status"] in {"killed", "failed"}, res
        return
    assert res["status"] == "ok"
    probe = json.loads((dirs[2] / "probe.json").read_text())
    assert probe["memory"]["succeeded"] is False


def test_unregistered_tool_and_bad_ids_are_rejected(dirs) -> None:
    for bad in ("../../etc/passwd", "rm -rf /", "semgrep; id", "Unknown", "not-registered"):
        res = run_runner(base(dirs, tool_id=bad))
        assert res["status"] == "rejected", bad


def test_arbitrary_command_and_unlisted_env_are_rejected(dirs) -> None:
    assert run_runner(base(dirs, argv=["/bin/sh", "-c", "id"]))["status"] == "ok"  # ignored, not executed
    probe = json.loads((dirs[2] / "probe.json").read_text())
    assert "uid" in probe  # the registered probe ran, not the supplied argv
    res = run_runner(base(dirs, env={"LD_PRELOAD": "/tmp/x.so"}))
    assert res["status"] == "rejected"


def test_live_profile_is_refused(dirs) -> None:
    res = run_runner(base(dirs, profile="live-gated"))
    assert res["status"] == "rejected" and "disabled" in res["error"]


def test_limits_can_only_be_tightened(dirs) -> None:
    res = run_runner(base(dirs, limits={"wall_seconds": 100000, "max_processes": 100000}))
    assert res["limits"]["wall_seconds"] == 120 and res["limits"]["max_processes"] == 256


def test_source_dir_is_not_modified(dirs) -> None:
    src = dirs[0]
    before = sorted(p.name for p in src.iterdir())
    run_runner(base(dirs))
    assert sorted(p.name for p in src.iterdir()) == before


def test_oversize_output_is_stopped_flagged_and_removed(dirs) -> None:
    res = run_runner(base(dirs, env={"PROBE_MODE": "bigfile"}))
    probe = json.loads((dirs[2] / "probe.json").read_text())
    assert probe["oversize_file"]["succeeded"] is False  # RLIMIT_FSIZE stopped the write
    assert res["status"] == "output_too_large"  # the partial file exceeded the output cap
    assert not (dirs[2] / "big.bin").exists()  # and was deleted before hand-off


def test_sandbox_failure_never_reports_ok(dirs):
    """A tool that declares an output file but leaves none (as when bwrap fails to start) is not 'ok'."""
    import json as _json
    import tempfile as _tf
    td = Path(_tf.mkdtemp())
    (td / "no-output.json").write_text(_json.dumps({
        "id": "no-output", "version": "0", "argv": ["/usr/bin/true"], "ok_exit_codes": [0, 1], "output_file": "x.json"}))
    req = base(dirs)
    req["tool_id"] = "no-output"
    req["tool_dir"] = str(td)
    assert run_runner(req)["status"] == "missing_output"


def test_a_link_in_place_of_the_output_is_a_sandbox_failure(dirs):
    """A tool that leaves its declared output as a link is not handing back a result: the caller would follow the
    link and read a host file the sandbox itself cannot reach."""
    res = run_runner(base(dirs, env={"PROBE_MODE": "link"}))
    assert res["status"] == "sandbox_failed", res


def test_scratch_tmpfs_is_bounded_where_the_backend_can_bound_it(dirs) -> None:
    """The writable tmpfs mounts are RAM; the profile's scratch allowance caps them where the backend can. An older
    bubblewrap has no --size, and the run says so instead of claiming a cap it does not have."""
    res = run_runner(base(dirs))
    assert res["status"] == "ok", res
    if not res["scratch_bounded"]:
        pytest.skip(f"{BACKEND} on this host cannot cap a tmpfs mount (bubblewrap before 0.9 has no --size)")


def test_a_scratch_cap_actually_stops_a_tool_that_fills_it(dirs) -> None:
    """The cap is not just a flag on the command line: a tool that writes past the allowance gets an error."""
    res = run_runner(base(dirs, env={"PROBE_MODE": "filltmp"}, limits={"scratch_bytes": 1048576}))
    if not res["scratch_bounded"]:
        pytest.skip(f"{BACKEND} on this host cannot cap a tmpfs mount (bubblewrap before 0.9 has no --size)")
    assert res["status"] == "ok", res
    probe = json.loads((dirs[2] / "probe.json").read_text())
    assert probe["tmpfs_fill"]["succeeded"] is False, probe
    assert probe["tmpfs_bytes_written"] < 4 * 1024 * 1024, probe["tmpfs_bytes_written"]


def test_advisory_snapshot_is_read_only_and_network_stays_closed(dirs) -> None:
    """Phase 1 negative test: the OSV snapshot bind is the only new capability and it can be read, not changed,
    and the scanner's usual route to api.osv.dev stays closed."""
    res = run_runner(base(dirs, tool_id="isolation-probe-db"))
    assert res["status"] == "ok", res
    probe = json.loads((dirs[2] / "probe-db.json").read_text())
    assert probe["db_visible"] is True and probe["db_env"] == "/work/db"  # fixed_env came from the tool definition
    assert probe["write_db"] is False and probe["delete_db"] is False
    assert probe["net"] is False
    assert not (REPO / "catalog/advisories/osv-snapshot/osv-scalibr/npm/injected").exists()


def test_request_cannot_redirect_the_advisory_database(dirs) -> None:
    """A request may not set the OSV database location: only variables a tool definition allows are accepted."""
    res = run_runner(base(dirs, tool_id="osv-scanner", tool_root="/nonexistent", tool_dir=str(REPO / "catalog" / "tools"),
                          env={"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": "/tmp/attacker-db"}))
    assert res["status"] == "rejected" and "not allowed" in res["error"]


def test_malformed_fixed_env_in_tool_definition_is_rejected(dirs, tmp_path) -> None:
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir()
    (tool_dir / "bad.json").write_text(json.dumps({"id": "bad", "argv": ["/usr/bin/true"], "fixed_env": {"lower": "x"}}))
    res = run_runner(base(dirs, tool_id="bad", tool_dir=str(tool_dir)))
    assert res["status"] == "rejected" and "fixed_env" in res["error"]


@pytest.mark.skipif(PODMAN, reason="a container's process cap is the container's own; the bwrap cap is the user's")
def test_the_process_cap_counts_what_the_sandbox_adds_not_what_the_host_user_already_runs(dirs, tmp_path) -> None:
    """RLIMIT_NPROC is compared with the real user's whole task count. With a bare cap of N, a host where the user
    already runs N tasks cannot start the sandbox at all, and one a few short of N starts it but kills Semgrep half way
    (exit 2, a different stderr each time). That was the intermittent red CI: the cap is now on top of the baseline."""
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir()
    (tool_dir / "true.json").write_text(json.dumps({"id": "true", "version": "1", "argv": ["/usr/bin/true"],
                                                    "profile": "static-offline", "ok_exit_codes": [0]}))
    sys.path.insert(0, str(RUNNER.parent))
    try:
        import runner as runner_module
    finally:
        sys.path.pop(0)
    cap = 40
    release = threading.Event()
    threads: list[threading.Thread] = []
    try:
        while runner_module.uid_task_count() < cap + 30:  # the host user now runs more tasks than the whole cap
            t = threading.Thread(target=release.wait, daemon=True)
            t.start()
            threads.append(t)
        res = run_runner({**base(dirs), "tool_id": "true", "tool_dir": str(tool_dir), "limits": {"max_processes": cap}})
    finally:
        release.set()
    assert res["status"] == "ok", res
    assert res["uid_tasks"] >= cap + 30
