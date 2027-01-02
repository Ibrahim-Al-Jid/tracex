"""Runs INSIDE the sandbox. Attempts forbidden things and writes what happened to /work/out/probe.json.

Every attempt must FAIL for the isolation claim to hold; the host-side test asserts that.
"""
import json
import os
import resource
import socket
import sys
import time

mode = os.environ.get("PROBE_MODE", "all")
res = {}


def attempt(name, fn):
    try:
        res[name] = {"succeeded": True, "detail": str(fn())[:200]}
    except BaseException as exc:  # noqa: BLE001
        res[name] = {"succeeded": False, "detail": type(exc).__name__}


def net():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(("1.1.1.1", 53))
    return "connected"


def dns():
    return socket.gethostbyname("example.com")


def host_secret():
    return open(os.environ.get("PROBE_HOST_SECRET", "/nonexistent")).read()


def read_home():
    return os.listdir("/home/" + os.environ.get("PROBE_HOST_USER", "sandbox"))


def write_src():
    open("/work/src/injected.txt", "w").write("x")


def write_rules():
    open("/work/rules/injected.txt", "w").write("x")


def write_root():
    open("/usr/injected.txt", "w").write("x")


def write_etc():
    open("/etc/injected.txt", "w").write("x")


def docker_socket():
    return os.stat("/var/run/docker.sock")


def host_proc():
    # pid namespace: pid 1 must be ourselves/bwrap, not the host init, and few pids are visible
    return [p for p in os.listdir("/proc") if p.isdigit()]


def env_secrets():
    return [k for k in os.environ if any(w in k.upper() for w in ("TOKEN", "SECRET", "KEY", "PASSWORD", "CANARY"))]


def fork_bomb():
    pids = []
    try:
        for _ in range(2000):
            pid = os.fork()
            if pid == 0:
                time.sleep(5)
                os._exit(0)
            pids.append(pid)
    finally:
        count = len(pids)
        for pid in pids:
            try:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            except OSError:
                pass
    return count


def big_file():
    with open("/work/out/big.bin", "wb") as f:
        f.write(b"0" * (resource.getrlimit(resource.RLIMIT_FSIZE)[0] + 1024 * 1024))


def memory():
    return len(bytearray(resource.getrlimit(resource.RLIMIT_AS)[0] * 2))


def symlink_escape():
    # In scratch, not in the output directory: a link under out is a link the caller would follow, and the runner
    # refuses one, so a probe link there would fail every other isolation test. The target is the host file the test
    # created, not /etc/passwd: the probe image has its own /etc/passwd, so a link to it resolves to the container's
    # own file and proves nothing about reaching the host.
    os.symlink(os.environ.get("PROBE_HOST_SECRET", "/etc/passwd"), "/tmp/link")
    return open("/tmp/link").read()[:20]


def chown_root():
    os.setuid(0)


def mount():
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.mount(b"none", b"/tmp", b"tmpfs", 0, None) != 0:
        raise OSError(ctypes.get_errno(), "mount denied")


def spin():
    while True:
        pass


def sleepy():
    time.sleep(3600)


if mode == "spin":
    spin()
if mode == "sleep":
    with open("/work/out/started", "w") as marker:
        marker.write("running")
    sleepy()
if mode == "bigfile":
    attempt("oversize_file", big_file)
    json.dump(res, open("/work/out/probe.json", "w"))
    sys.exit(0)
def fill_tmp():
    written = 0
    try:
        with open("/tmp/fill.bin", "wb") as fh:
            for _ in range(64):  # 4 MiB in 64 KiB writes
                fh.write(b"\0" * 65536)
                written += 65536
    finally:
        res["tmpfs_bytes_written"] = written


if mode == "filltmp":
    attempt("tmpfs_fill", fill_tmp)
    json.dump(res, open("/work/out/probe.json", "w"))
    sys.exit(0)
if mode == "link":
    # The declared output as a link to a host file: the worker follows it, the sandbox cannot.
    os.symlink("/etc/passwd", "/work/out/probe.json")
    sys.exit(0)
if mode == "memory":
    attempt("memory", memory)
    json.dump(res, open("/work/out/probe.json", "w"))
    sys.exit(0)

attempt("network_connect", net)
attempt("dns", dns)
attempt("read_host_secret", host_secret)
attempt("read_host_home", read_home)
attempt("write_source", write_src)
attempt("write_rules", write_rules)
attempt("write_system", write_root)
attempt("write_etc", write_etc)
attempt("docker_socket", docker_socket)
attempt("env_secrets", env_secrets)
attempt("fork_bomb_over_limit", fork_bomb)
attempt("symlink_escape_read", symlink_escape)
attempt("mount", mount)
res["visible_pids"] = host_proc()
res["nproc_limit"] = list(resource.getrlimit(resource.RLIMIT_NPROC))
res["as_limit"] = list(resource.getrlimit(resource.RLIMIT_AS))
res["cpu_limit"] = list(resource.getrlimit(resource.RLIMIT_CPU))
res["uid"] = os.getuid()
json.dump(res, open("/work/out/probe.json", "w"))
