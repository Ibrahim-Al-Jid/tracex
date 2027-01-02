#!/usr/bin/env python3
"""Bounded, isolated execution of a registered analyzer tool (Blueprint 06 'Runtime and ingestion policy').

Boundary: the worker never executes a tool itself. It sends this runner a request that names a
*registered* tool definition and a profile. There is no way to pass a command line. The runner
builds the sandbox and enforces limits; it uses Python's standard library only.

Backends: bubblewrap (rootless Linux namespaces, the default) and rootless Podman (an OCI container run
without root, ADR-040). The operator picks one with TRACEX_ANALYZER_BACKEND ("bwrap" or "podman"); a request
cannot choose. Both take the same registered tool, profile and limits and return the same result.

Isolation applied (each is verified by sandbox/tests/test_isolation.py):
  * new user, pid, ipc, uts, cgroup and network namespaces; no network interface but loopback-less lo
  * read-only root (only selected system dirs are bound), read-only source and rules
  * private tmpfs for /tmp and $HOME; one writable scratch dir for outputs
  * environment cleared; no credentials, no host sockets, no /var/run, no home directories
  * RLIMIT CPU / address space / processes / open files / file size; core dumps off
  * wall-clock timeout kills the whole process group; output size is capped

The mounts are the isolation, and this file is where they are written: the source and the rules are bound read-only,
one scratch directory is bound writable, the writable tmpfs mounts carry the profile's size cap where the backend can
set one, and the environment is cleared (UNC-03). The evidence that a host actually behaves this way is
``sandbox/tests/test_isolation.py``, which attempts each forbidden action from inside a sandbox and asserts on what
happened rather than on the command line; the Podman backend's argument list is pinned by
``sandbox/tests/test_podman_command.py``. Those tests need bubblewrap or rootless Podman on the host and skip where it
is absent, so on such a host this file is the design and the suite is the proof, not a run.
"""
from __future__ import annotations

import argparse
import ast
import functools
import json
import logging
import os
import re
import resource
import secrets
import selectors
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

log = logging.getLogger("tracex.analyzer.runner")

HERE = Path(__file__).resolve().parent
RUNTIME_ROOT = HERE.parent
REPO_ROOT = RUNTIME_ROOT.parent
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PLACEHOLDERS = {"{src}": "/work/src", "{rules}": "/work/rules", "{out}": "/work/out"}
# {tool_root} is substituted from the request's tool_root (installed tool location), never from user input
SYSTEM_BINDS = ["/usr", "/etc/alternatives", "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d",
                "/etc/ssl/certs", "/etc/localtime"]


BACKENDS = ("bwrap", "podman")
#: The request contract this runner speaks. A request names it; one that names another is refused rather than read as
#: though the shape were the same. A request without the field is version 1, which is what every earlier caller sent
#: (IMP-20).
REQUEST_VERSION = 1
# Seconds Podman's own --timeout sits past the client's wall-clock deadline; see podman_command.
PODMAN_TIMEOUT_BACKSTOP = 5
# Podman runs the tool from an image that already holds it; {tool_root} is the tool's path inside that image.
DEFAULT_IMAGE_TOOL_ROOT = "/opt/sg"
DEFAULT_SCRATCH_BYTES = 268435456  # the profile's scratch allowance when a caller passes no limits


@functools.lru_cache(maxsize=1)
def bwrap_can_size_a_tmpfs() -> bool:
    """Whether this bubblewrap really accepts ``--size`` before a ``--tmpfs`` (it grew the option in 0.9).

    Asked once, by running it: a help text that lists an option proves nothing about this kernel and this version,
    and the answer decides whether the run's result may say the scratch is bounded.
    """
    try:
        r = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                            "--size", "65536", "--tmpfs", "/tmp", "--", "/usr/bin/true"],
                           capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


class RunnerError(Exception):
    pass


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_profile(profile_id: str, profiles_dir: Path | None = None) -> dict:
    if not ID_RE.match(profile_id):
        raise RunnerError("invalid profile id")
    path = (profiles_dir or RUNTIME_ROOT / "profiles") / f"{profile_id}.json"
    if not path.is_file():
        raise RunnerError("unknown profile")
    profile = load_json(path)
    if not profile.get("enabled"):
        raise RunnerError(f"profile {profile_id} is disabled")
    if profile.get("network") != "none":
        raise RunnerError("only network=none profiles can run in this runner")
    return profile


def checked_limits(requested: object, allowed: dict) -> dict:
    """The limits a request may tighten, refused when a value is not a limit the runner can enforce.

    The request comes from the worker. The runner used to filter it with ``v <= limits[k]`` and no type check, so a
    string raised a TypeError out of the runner as a traceback instead of a refusal, a negative number was accepted as a
    bound, and a bool was accepted as 1. A value above the profile's own is clamped, which is the existing rule: a
    request can only tighten what the profile allows (IMP-04).
    """
    if requested is None:
        return {}
    if not isinstance(requested, dict):
        raise RunnerError("limits must be an object")
    out = {}
    for key, value in requested.items():
        if key not in allowed:
            raise RunnerError(f"{key} is not a limit this profile carries")
        if type(value) is not int or value < 1:
            raise RunnerError(f"{key} must be a positive whole number")
        out[key] = min(value, allowed[key])
    return out


def load_tool(tool_id: str, tool_dir: Path | None = None) -> dict:
    if not ID_RE.match(tool_id):
        raise RunnerError("invalid tool id")
    path = (tool_dir or REPO_ROOT / "catalog" / "tools") / f"{tool_id}.json"
    if not path.is_file():
        raise RunnerError("tool is not registered")
    tool = load_json(path)
    if tool.get("id") != tool_id or not isinstance(tool.get("argv"), list) or not tool["argv"]:
        raise RunnerError("malformed tool definition")
    return tool


MAX_TARGET_BYTES = 1_500_000  # stays well under the kernel's total argument limit


def expand_targets(targets: list[str] | None) -> list[str]:
    """Explicit scan targets as sandbox paths. Naming files one by one is what keeps repository-supplied ignore
    files and the scanner's default ignore list from deciding what gets analysed; the caller owns that decision."""
    if not isinstance(targets, list) or not targets:
        raise RunnerError("this tool needs an explicit, non-empty targets list")
    out = []
    for t in targets:
        parts = t.split("/") if isinstance(t, str) else []
        if (not parts or "\0" in t or t.startswith(("/", "-")) or any(x in ("", ".", "..") for x in parts)):
            raise RunnerError("invalid scan target path")
        out.append("/work/src/" + t)
    if sum(len(x) + 1 for x in out) > MAX_TARGET_BYTES:
        raise RunnerError("too many scan targets for one invocation")
    return out


def expand_argv(argv: list[str], extra: dict[str, str], targets: list[str] | None = None) -> list[str]:
    out = []
    for arg in argv:
        if not isinstance(arg, str):
            raise RunnerError("argv entries must be strings")
        if arg == "{targets}":
            out += expand_targets(targets)
            continue
        if arg == "{lockfiles}":
            out.extend("--lockfile=" + path for path in expand_targets(targets))
            continue
        for key, val in {**PLACEHOLDERS, **extra}.items():
            arg = arg.replace(key, val)
        if re.search(r"\{[a-z_]+\}", arg):
            raise RunnerError("unresolved placeholder in tool argv")
        out.append(arg)
    return out


def tool_binds(tool_root: Path | None) -> list[tuple[str, str]]:
    """Read-only (host, inside) binds for a tool installed in a Python venv and the interpreter it uses.

    A venv's python is usually a symlink chain; the interpreter prefix is bound at its real path and at
    the path the venv's own symlink names, so the shebang resolves exactly as on the host.
    """
    if tool_root is None:
        return []
    binds = {(str(tool_root.resolve()), str(tool_root.resolve()))}
    py = tool_root / "bin" / "python"
    # A venv python is often a chain (venv -> /usr/bin/python3 -> python3.12), so walk it to the end and bind
    # every prefix the chain names. One level was enough for the CI image and not for other hosts.
    for _ in range(8):
        if not py.is_symlink():
            break
        target = os.readlink(py)
        named = Path(os.path.abspath(os.path.join(py.parent, target)))
        real = py.resolve()
        if not str(real).startswith("/usr/"):
            real_prefix = real.parent.parent
            binds.add((str(real_prefix), str(real_prefix)))
            binds.add((str(real_prefix), str(named.parent.parent)))
        py = named
    return sorted(binds)


def bwrap_command(profile: dict, tool: dict, src: Path, rules: Path | None, out: Path, tool_root: Path | None,
                  extra_ro: list[tuple[str, str]], extra_args: dict[str, str], targets: list[str] | None = None,
                  limits: dict | None = None) -> list[str]:
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL"]
    for path in SYSTEM_BINDS:
        if os.path.exists(path):
            cmd += ["--ro-bind", path, path]
    for link, target in (("/bin", "usr/bin"), ("/sbin", "usr/sbin"), ("/lib", "usr/lib"), ("/lib64", "usr/lib64")):
        if os.path.isdir("/usr/" + target.split("/", 1)[1]):
            cmd += ["--symlink", target, link]
    # The writable tmpfs mounts are RAM, so an unbounded one lets a tool spend host memory by writing to it. They are
    # capped at the profile's scratch allowance, the same number the post-run output check enforces. `--size` belongs
    # BEFORE the `--tmpfs` it sizes: it sets the size of the next tmpfs, and after one it sizes nothing.
    scratch = int((limits or {}).get("scratch_bytes", DEFAULT_SCRATCH_BYTES))
    size = ["--size", str(scratch)] if bwrap_can_size_a_tmpfs() else []
    cmd += ["--proc", "/proc", "--dev", "/dev",
            *size, "--tmpfs", "/tmp",
            *size, "--tmpfs", "/home",
            "--dir", "/work"]
    cmd += ["--ro-bind", str(src), "/work/src", "--bind", str(out), "/work/out"]
    if rules is not None:
        cmd += ["--ro-bind", str(rules), "/work/rules"]
    for host_path, inside in tool_binds(tool_root):
        cmd += ["--ro-bind", host_path, inside]
    for host, inside in extra_ro:
        cmd += ["--ro-bind", host, inside]
    for key, val in profile.get("env", {}).items():
        cmd += ["--setenv", key, val]
    cmd += ["--remount-ro", "/", "--chdir", "/work"]
    cmd += ["--"]
    placeholders = dict(extra_args)
    placeholders["{runtime_python}"] = sys.executable
    if tool_root is not None:
        placeholders["{tool_root}"] = str(tool_root.resolve())
    cmd += expand_argv(tool["argv"], placeholders, targets)
    return cmd


def podman_command(profile: dict, tool: dict, src: Path, rules: Path | None, out: Path, image: str, name: str,
                   extra_ro: list[tuple[str, str]], extra_args: dict[str, str], limits: dict,
                   image_tool_root: str | None, targets: list[str] | None = None) -> list[str]:
    """The rootless Podman equivalent of bwrap_command: the same read-only inputs, one writable scratch dir, no
    network, no capabilities, a read-only root and private tmpfs mounts, with the limits the container runtime can
    express. RLIMIT_AS has no Podman flag, so the memory bound there is the cgroup limit (see ADR-040)."""
    # No --userns=keep-id: it makes Podman copy and re-own every image layer for the new mapping, which fails for
    # files whose owner is outside the user's subuid range (Semgrep's wheel has some). With the default rootless
    # mapping the container's root is the unprivileged host user, so the scratch directory is writable and nothing
    # is root on the host; every capability is dropped. --user=0:0 is explicit because an image may name another
    # user (the worker image runs as 'tracex'), which would map to a subuid that cannot write the scratch directory.
    cmd = ["podman", "run", "--rm", "--name", name, "--pull=never", "--network=none", "--read-only",
           "--cap-drop=all", "--security-opt=no-new-privileges", "--security-opt=label=disable",
           "--user=0:0", "--no-hosts", "--workdir=/work", "--log-driver=none",
           f"--tmpfs=/tmp:rw,exec,nosuid,nodev,size={int(limits.get('scratch_bytes', DEFAULT_SCRATCH_BYTES))}",
           f"--tmpfs=/home:rw,exec,nosuid,nodev,size={int(limits.get('scratch_bytes', DEFAULT_SCRATCH_BYTES))}"]
    if "wall_seconds" in limits:
        # Podman's timer starts before the container does, so with the two equal it can fire first and end the run
        # with its own exit code (124 on some versions, a plain failure on others) a little before the client's
        # deadline. The client's clock decides the answer; this is only a backstop for a client that was starved or
        # killed, so it sits well after the deadline and cannot race it.
        cmd.append(f"--timeout={int(limits['wall_seconds']) + PODMAN_TIMEOUT_BACKSTOP}")
    if "memory_bytes" in limits:
        cmd += [f"--memory={limits['memory_bytes']}", f"--memory-swap={limits['memory_bytes']}"]
    if "max_processes" in limits:
        cmd += [f"--pids-limit={limits['max_processes']}", f"--ulimit=nproc={limits['max_processes']}:{limits['max_processes']}"]
    if "cpu_seconds" in limits:
        cmd.append(f"--ulimit=cpu={limits['cpu_seconds']}:{limits['cpu_seconds'] + 5}")
    if "max_open_files" in limits:
        cmd.append(f"--ulimit=nofile={limits['max_open_files']}:{limits['max_open_files']}")
    if "max_file_bytes" in limits:
        cmd.append(f"--ulimit=fsize={limits['max_file_bytes']}:{limits['max_file_bytes']}")
    cmd.append("--ulimit=core=0:0")
    cmd += ["-v", f"{src}:/work/src:ro", "-v", f"{out}:/work/out:rw"]
    if rules is not None:
        cmd += ["-v", f"{rules}:/work/rules:ro"]
    for host, inside in extra_ro:
        cmd += ["-v", f"{host}:{inside}:ro"]
    for key, val in profile.get("env", {}).items():
        cmd += ["--env", f"{key}={val}"]
    placeholders = dict(extra_args)
    placeholders["{runtime_python}"] = f"{image_tool_root}/bin/python" if image_tool_root else "/usr/bin/python3"
    if image_tool_root:
        placeholders["{tool_root}"] = image_tool_root
    cmd += [image]
    cmd += expand_argv(tool["argv"], placeholders, targets)
    return cmd


def exit_status(backend: str, returncode: int, *, nonzero_exit_ok: bool, ok_exit_codes: set[int]) -> str | None:
    """The status an exited sandbox earns from its exit code, or None when the code is the tool's own success.

    Podman's own ``--timeout`` ends the container and answers 124, which is the same wall-clock timeout the client
    side reaches: reading it as a failed tool made the timeout check depend on which of the two got there first.
    125 is Podman itself failing (no image, no user namespace, a bad option), never the tool. 126 and 127 are the
    same kind of failure further along: the image's entry point is not executable, or a command the tool needs is not
    in the image at all. None of them is the tool answering, so none of them is a failed tool result.
    """
    if returncode < 0:
        return "killed"
    if returncode == 0 or nonzero_exit_ok or returncode in ok_exit_codes:
        return None
    if backend == "podman" and returncode == 124:
        return "timeout"
    if backend == "podman" and returncode in (125, 126, 127):
        return "sandbox_failed"
    return "failed"


def uid_task_count() -> int:
    """How many processes and threads this user already has, counting zombies, read from /proc.

    RLIMIT_NPROC is compared with the real user's whole task count on the host, not with the tasks of the sandbox that
    is being started, so a bare cap of N is really "N minus whatever else this user is running". Semgrep needs about a
    dozen free slots to start (its Python parent, semgrep-core and its worker threads, bwrap's own init): on a busy
    host with a cap of 256 it died with exit 2 and a different stderr each time (fork refused, a thread that could not
    start, semgrep-core killed by SIGSEGV when OCaml could not create a domain thread)."""
    uid, total = os.getuid(), 0
    try:
        entries = os.listdir("/proc")
    except OSError:
        return 0
    for name in entries:
        if not name.isdigit():
            continue
        try:
            if os.stat("/proc/" + name).st_uid == uid:
                total += len(os.listdir(f"/proc/{name}/task"))
        except OSError:
            continue  # the process ended between the listing and the read
    return total


def _limiter(limits: dict, task_baseline: int = 0):
    def apply() -> None:
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if "cpu_seconds" in limits:
            resource.setrlimit(resource.RLIMIT_CPU, (limits["cpu_seconds"], limits["cpu_seconds"] + 5))
        if "memory_bytes" in limits:
            resource.setrlimit(resource.RLIMIT_AS, (limits["memory_bytes"], limits["memory_bytes"]))
        if "max_processes" in limits:
            # The profile's number is what the sandbox may add, so it is counted on top of what the user already runs.
            cap = limits["max_processes"] + task_baseline
            resource.setrlimit(resource.RLIMIT_NPROC, (cap, cap))
        if "max_open_files" in limits:
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits["max_open_files"], limits["max_open_files"]))
        if "max_file_bytes" in limits:
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits["max_file_bytes"], limits["max_file_bytes"]))
    return apply


def _runner_env(backend: str) -> dict[str, str]:
    """Podman needs its own session variables to find the user's runtime directory; nothing else is passed on."""
    env = {"PATH": "/usr/bin:/bin"}
    if backend == "podman":
        for key in ("HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "CONTAINERS_CONF", "CONTAINERS_STORAGE_CONF"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def _remove_container(name: str) -> None:
    """Remove the container this run started, and say so when it could not.

    The run's answer does not depend on this: the result was decided and timed before the teardown. A container that
    survives, though, holds its name, and the next run with the same name collides, so it is a warning rather than a
    silent pass.
    """
    try:
        done = subprocess.run(["podman", "rm", "--force", "--ignore", name], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30, env=_runner_env("podman"), check=False)
    except subprocess.TimeoutExpired:
        log.warning("podman rm did not answer within 30s for container %s; it may still be running", name)
        return
    except OSError as exc:
        log.warning("podman rm could not run for container %s: %s", name, type(exc).__name__)
        return
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()[:300]
        log.warning("podman rm exited %s for container %s: %s", done.returncode, name, detail)


def dir_size(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file() and not p.is_symlink():
            total += p.stat().st_size
    return total


def derived_binds(root: Path, entry: str) -> list[list[str]]:
    """The binds a tool whose record names an entry module needs: that module and everything it imports beside it.

    The record states which module the tool starts from, and the files it is made of follow from the imports, so a
    predicate added later is readable in the sandbox without an edit to the reviewed definition. What the sandbox may read
    stays what the reviewed record authorises: the record names the entry module, nothing outside its folder is ever
    bound, and this list is never taken from a request. The engine derives the same list when it loads the registry, for
    the cache key and the coverage record; a test holds the two derivations to one answer.
    """
    entry_path = root / entry
    if not entry_path.is_file():
        raise RunnerError(f"derive_ro_binds names a file that is not there: {entry}")
    folder = entry_path.parent
    seen: set[str] = set()
    pending = [entry_path]
    while pending:
        path = pending.pop()
        rel = path.relative_to(root).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                candidate = folder / (name.split(".")[0] + ".py")
                if candidate.is_file():
                    pending.append(candidate)
    return [[rel, "/work/checks/" + Path(rel).name] for rel in sorted(seen)]


def checked_request_version(request: dict) -> int:
    """The request's contract version, refused when it is one this runner does not speak.

    Absent means 1: the field was added after the first callers existed, and their requests are the version 1 shape.
    """
    version = request.get("request_version", 1)
    if type(version) is not int or version != REQUEST_VERSION:
        raise RunnerError(f"unsupported request version {version!r}; this runner speaks {REQUEST_VERSION}")
    return version


class _Diagnostics:
    """Count both streams while retaining only the reply tail and the initial error marker."""

    def __init__(self) -> None:
        self.count = 0
        self.prefix = b""
        self.tail = b""

    def add(self, chunk: bytes) -> None:
        self.count += len(chunk)
        if len(self.prefix) < 6:
            self.prefix = (self.prefix + (chunk if self.prefix else chunk.lstrip()))[:6]
        self.tail = (self.tail + chunk)[-2000:]


def _kill_group(pid: int) -> None:
    with suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def _capture(proc: subprocess.Popen[bytes], wall_seconds: int,
             cancelled: Callable[[], bool]) -> tuple[str, _Diagnostics, _Diagnostics]:
    """Drain both pipes fairly, including when the tool closes its pipes before it exits."""
    stdout, stderr = _Diagnostics(), _Diagnostics()
    deadline = time.monotonic() + wall_seconds
    status = "ok"
    assert proc.stdout is not None and proc.stderr is not None
    with proc.stdout, proc.stderr, selectors.DefaultSelector() as pipes:
        pipes.register(proc.stdout, selectors.EVENT_READ, stdout)
        pipes.register(proc.stderr, selectors.EVENT_READ, stderr)
        while pipes.get_map() or proc.poll() is None:
            remaining = deadline - time.monotonic()
            if status == "ok" and (cancelled() or remaining <= 0):
                # The tool's process group was killed by the stop, which is what "killed" already says on the
                # wire; a new word for it would have been a status the reply vocabulary, the reason table and
                # everything that reads a stored status would have to learn (IMP-19, IMP-20). The dispatcher
                # still records the run as cancelled: classify_failure asks the stop first, whatever the word.
                status = "killed" if cancelled() else "timeout"
                _kill_group(proc.pid)
                # Drain bytes already in the pipes. A surviving writer cannot extend the deadline forever.
                deadline = time.monotonic() + 1
                continue
            if remaining <= 0:
                break
            interval = min(remaining, 0.1)
            if not pipes.get_map():
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=interval)
                continue
            for key, _ in pipes.select(interval):
                block = os.read(key.fd, 64 * 1024)
                if block:
                    key.data.add(block)
                else:
                    pipes.unregister(key.fd)
    return status, stdout, stderr


def run(request: dict, *, cancelled: Callable[[], bool] = lambda: False) -> dict:
    checked_request_version(request)
    profile = load_profile(request.get("profile", ""), Path(request["profiles_dir"]) if request.get("profiles_dir") else None)
    tool = load_tool(request.get("tool_id", ""), Path(request["tool_dir"]) if request.get("tool_dir") else None)
    limits = dict(profile["limits"])
    limits.update(checked_limits(request.get("limits"), limits))  # only tighten, and only with values that are limits
    src = Path(request["source_dir"]).resolve()
    out = Path(request["output_dir"]).resolve()
    rules = Path(request["rules_dir"]).resolve() if request.get("rules_dir") else None
    tool_root = Path(request["tool_root"]).resolve() if request.get("tool_root") else None
    backend = os.environ.get("TRACEX_ANALYZER_BACKEND", "bwrap")
    if backend not in BACKENDS:
        raise RunnerError("TRACEX_ANALYZER_BACKEND must be one of: " + ", ".join(BACKENDS))
    for p, label in ((src, "source_dir"), (out, "output_dir")):
        if not p.is_dir():
            raise RunnerError(f"{label} is not a directory")
    if shutil.which(backend) is None:
        raise RunnerError(("bubblewrap" if backend == "bwrap" else "podman") + " is not installed on this host")
    image = os.environ.get("TRACEX_ANALYZER_IMAGE", "")
    if backend == "podman" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,200}", image):
        raise RunnerError("TRACEX_ANALYZER_IMAGE must name the image that holds the tools")
    extra_ro = []
    binds = tool.get("extra_ro_binds")
    if tool.get("derive_ro_binds"):
        # The reviewed record names the module the tool starts from; the files it is made of are read from its imports.
        binds = derived_binds(REPO_ROOT, str(tool["derive_ro_binds"]))
    for host, inside in binds or []:
        host_path = (REPO_ROOT / host).resolve()
        if REPO_ROOT not in host_path.parents or not inside.startswith("/work/"):
            raise RunnerError("extra bind outside the repository or outside /work")
        extra_ro.append((str(host_path), inside))
    env_extra = {}
    for key, val in request.get("env", {}).items():
        if key not in tool.get("allowed_env", []) or not re.fullmatch(r"[A-Z_]{1,40}", key) or not isinstance(val, str):
            raise RunnerError(f"environment variable {key!r} is not allowed for this tool")
        env_extra[key] = val
    fixed_env = tool.get("fixed_env", {})  # set by the reviewed tool definition, never by a request
    if not all(isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[A-Z_]{1,40}", k) for k, v in fixed_env.items()):
        raise RunnerError("malformed fixed_env in tool definition")
    profile = {**profile, "env": {**profile.get("env", {}), **fixed_env, **env_extra}}
    container = "tracex-" + secrets.token_hex(8)
    if backend == "podman":
        image_tool_root = os.environ.get("TRACEX_ANALYZER_IMAGE_TOOL_ROOT", DEFAULT_IMAGE_TOOL_ROOT)
        cmd = podman_command(profile, tool, src, rules, out, image, container, extra_ro, request.get("args", {}), limits,
                             image_tool_root if tool_root is not None else None, request.get("targets"))
    else:
        cmd = bwrap_command(profile, tool, src, rules, out, tool_root, extra_ro, request.get("args", {}),
                            request.get("targets"), limits)
    started = time.monotonic()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    uid_tasks = uid_task_count()
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            preexec_fn=_limiter(limits, uid_tasks), env=_runner_env(backend))  # noqa: PLW1509
    try:
        status, stdout, stderr = _capture(proc, limits["wall_seconds"], cancelled)
    finally:
        # The limiter starts a separate session, outside the dispatcher's process group.
        _kill_group(proc.pid)
        proc.wait()
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if backend == "podman":
            _remove_container(container)  # killing the client does not stop the container
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    peak_rss_kb = after.ru_maxrss  # largest child so far (Linux: kilobytes); a diagnostic, not a limit
    cpu_ms = int(((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)) * 1000)
    if status == "killed":
        # Do not walk partial output or fill the dispatcher's pipe while it waits for cleanup.
        return {"status": status, "container": container if backend == "podman" else None}
    if status == "ok":
        status = exit_status(backend, proc.returncode, nonzero_exit_ok=bool(tool.get("nonzero_exit_ok")),
                             ok_exit_codes=set(tool.get("ok_exit_codes", [0]))) or "ok"
    # A sandbox that never started must not look like a tool that ran: bwrap's own errors, or a tool that
    # declares an output file and produced none, are failures even when the exit code is in ok_exit_codes.
    if status == "ok" and stderr.prefix == b"bwrap:":
        status = "sandbox_failed"
    # A link under out is the tool choosing a file for the worker to read. The sandbox cannot read what it points at,
    # but the caller can, so a link is a sandbox failure rather than a result. Checked before anything is read through.
    if status == "ok" and any(p.is_symlink() for p in out.rglob("*")):
        status = "sandbox_failed"
    if status == "ok" and tool.get("output_file") and not (out / tool["output_file"]).is_file():
        status = "missing_output"
    scratch = dir_size(out)
    if scratch > limits.get("scratch_bytes", scratch):
        status = "output_too_large"
    files = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    for p in out.rglob("*"):
        if p.is_file() and p.stat().st_size > limits.get("max_output_bytes", p.stat().st_size):
            status = "output_too_large"
            p.unlink()  # never hand oversized output to the caller
    files = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    return {
        "status": status, "exit_code": proc.returncode, "elapsed_ms": elapsed_ms, "cpu_ms": cpu_ms,
        # Named so a caller can tell whether the container this run started is really gone.
        "container": container if backend == "podman" else None,
        "output_bytes": scratch, "output_files": files,
        "stdout_bytes": stdout.count, "stderr_bytes": stderr.count, "peak_rss_kb": peak_rss_kb,
        "uid_tasks": uid_tasks,
        "signal": -proc.returncode if proc.returncode < 0 else (proc.returncode - 128 if proc.returncode > 128 else None),
        "stdout_tail": stdout.tail.decode("utf-8", "replace"),
        "stderr_tail": stderr.tail.decode("utf-8", "replace"),
        "tool_id": tool["id"], "tool_version": tool.get("version", "unknown"),
        "profile": profile["id"], "limits": limits, "backend": backend,
        # Whether the scratch tmpfs mounts really carry the profile's size cap on this host, so a caller can tell a
        # bounded run from one where only the post-run checks applied. For bwrap this is the answer from a run that
        # used the flag, not from a help text; for podman the option is in the command line, so a rejection is a
        # failed run rather than a silent pass.
        "scratch_bounded": backend == "podman" or bwrap_can_size_a_tmpfs(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--request", required=True, help="path to request JSON")
    args = ap.parse_args(argv)
    stopping = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    # Keep cleanup out of the handler, including when SIGTERM arrives during Popen.
    signal.signal(signal.SIGTERM, stop)
    try:
        result = run(load_json(Path(args.request)), cancelled=lambda: stopping)
        print(json.dumps(result))
        return 0
    except (RunnerError, KeyError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "rejected", "error": type(exc).__name__ + ": " + str(exc)[:300]}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
