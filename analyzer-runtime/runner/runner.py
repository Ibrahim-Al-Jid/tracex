#!/usr/bin/env python3
"""Bounded, isolated execution of a registered analyzer tool (Blueprint 06 'Runtime and ingestion policy').

Boundary: the worker never executes a tool itself. It sends this runner a request that names a
*registered* tool definition and a profile. There is no way to pass a command line. The runner
builds the sandbox and enforces limits; it uses Python's standard library only.

Backend implemented here: bubblewrap (rootless Linux namespaces). Rootless OCI images are the
production target and are not implemented in the foundation (ADR-007, docs/foundation/known-gaps.md).

Isolation applied (each is verified by analyzer-runtime/tests/test_isolation.py):
  * new user, pid, ipc, uts, cgroup and network namespaces; no network interface but loopback-less lo
  * read-only root (only selected system dirs are bound), read-only source and rules
  * private tmpfs for /tmp and $HOME; one writable scratch dir for outputs
  * environment cleared; no credentials, no host sockets, no /var/run, no home directories
  * RLIMIT CPU / address space / processes / open files / file size; core dumps off
  * wall-clock timeout kills the whole process group; output size is capped
"""
from __future__ import annotations

import argparse
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNTIME_ROOT = HERE.parent
REPO_ROOT = RUNTIME_ROOT.parent
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PLACEHOLDERS = {"{src}": "/work/src", "{rules}": "/work/rules", "{out}": "/work/out"}
# {tool_root} is substituted from the request's tool_root (installed tool location), never from user input
SYSTEM_BINDS = ["/usr", "/etc/alternatives", "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d",
                "/etc/ssl/certs", "/etc/localtime"]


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


def load_tool(tool_id: str, tool_dir: Path | None = None) -> dict:
    if not ID_RE.match(tool_id):
        raise RunnerError("invalid tool id")
    path = (tool_dir or REPO_ROOT / "tool-definitions") / f"{tool_id}.json"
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
                  extra_ro: list[tuple[str, str]], extra_args: dict[str, str], targets: list[str] | None = None) -> list[str]:
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL"]
    for path in SYSTEM_BINDS:
        if os.path.exists(path):
            cmd += ["--ro-bind", path, path]
    for link, target in (("/bin", "usr/bin"), ("/sbin", "usr/sbin"), ("/lib", "usr/lib"), ("/lib64", "usr/lib64")):
        if os.path.isdir("/usr/" + target.split("/", 1)[1]):
            cmd += ["--symlink", target, link]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home", "--dir", "/work"]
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
    if tool_root is not None:
        placeholders["{tool_root}"] = str(tool_root)
    cmd += expand_argv(tool["argv"], placeholders, targets)
    return cmd


def _limiter(limits: dict):
    def apply() -> None:
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if "cpu_seconds" in limits:
            resource.setrlimit(resource.RLIMIT_CPU, (limits["cpu_seconds"], limits["cpu_seconds"] + 5))
        if "memory_bytes" in limits:
            resource.setrlimit(resource.RLIMIT_AS, (limits["memory_bytes"], limits["memory_bytes"]))
        if "max_processes" in limits:
            resource.setrlimit(resource.RLIMIT_NPROC, (limits["max_processes"], limits["max_processes"]))
        if "max_open_files" in limits:
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits["max_open_files"], limits["max_open_files"]))
        if "max_file_bytes" in limits:
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits["max_file_bytes"], limits["max_file_bytes"]))
    return apply


def dir_size(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file() and not p.is_symlink():
            total += p.stat().st_size
    return total


def run(request: dict) -> dict:
    profile = load_profile(request.get("profile", ""), Path(request["profiles_dir"]) if request.get("profiles_dir") else None)
    tool = load_tool(request.get("tool_id", ""), Path(request["tool_dir"]) if request.get("tool_dir") else None)
    limits = dict(profile["limits"])
    limits.update({k: v for k, v in request.get("limits", {}).items() if k in limits and v <= limits[k]})  # only tighten
    src = Path(request["source_dir"]).resolve()
    out = Path(request["output_dir"]).resolve()
    rules = Path(request["rules_dir"]).resolve() if request.get("rules_dir") else None
    tool_root = Path(request["tool_root"]).resolve() if request.get("tool_root") else None
    for p, label in ((src, "source_dir"), (out, "output_dir")):
        if not p.is_dir():
            raise RunnerError(f"{label} is not a directory")
    if shutil.which("bwrap") is None:
        raise RunnerError("bubblewrap is not installed on this host")
    extra_ro = []
    for host, inside in tool.get("extra_ro_binds", []):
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
    cmd = bwrap_command(profile, tool, src, rules, out, tool_root, extra_ro, request.get("args", {}), request.get("targets"))
    started = time.monotonic()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            preexec_fn=_limiter(limits), env={"PATH": "/usr/bin:/bin"})  # noqa: PLW1509
    status = "ok"
    try:
        stdout, stderr = proc.communicate(timeout=limits["wall_seconds"])
    except subprocess.TimeoutExpired:
        status = "timeout"
        os.killpg(proc.pid, signal.SIGKILL)
        stdout, stderr = proc.communicate()
    elapsed_ms = int((time.monotonic() - started) * 1000)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    peak_rss_kb = after.ru_maxrss  # largest child so far (Linux: kilobytes); a diagnostic, not a limit
    cpu_ms = int(((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)) * 1000)
    try:  # make sure nothing in the group survives
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if status == "ok" and proc.returncode < 0:
        status = "killed"
    elif status == "ok" and proc.returncode != 0 and not tool.get("nonzero_exit_ok"):
        ok_codes = set(tool.get("ok_exit_codes", [0]))
        status = "ok" if proc.returncode in ok_codes else "failed"
    # A sandbox that never started must not look like a tool that ran: bwrap's own errors, or a tool that
    # declares an output file and produced none, are failures even when the exit code is in ok_exit_codes.
    if status == "ok" and stderr.lstrip().startswith(b"bwrap:"):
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
        "output_bytes": scratch, "output_files": files,
        "stdout_bytes": len(stdout), "stderr_bytes": len(stderr), "peak_rss_kb": peak_rss_kb,
        "signal": -proc.returncode if proc.returncode < 0 else (proc.returncode - 128 if proc.returncode > 128 else None),
        "stdout_tail": stdout[-2000:].decode("utf-8", "replace"),
        "stderr_tail": stderr[-2000:].decode("utf-8", "replace"),
        "tool_id": tool["id"], "tool_version": tool.get("version", "unknown"),
        "profile": profile["id"], "limits": limits,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--request", required=True, help="path to request JSON")
    args = ap.parse_args(argv)
    try:
        result = run(load_json(Path(args.request)))
        print(json.dumps(result))
        return 0
    except (RunnerError, KeyError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "rejected", "error": type(exc).__name__ + ": " + str(exc)[:300]}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
