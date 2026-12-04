# ADR-040: A rootless Podman backend for the analyzer runner

Status: **accepted** (4 Dec 2026), decided by the tech lead under Ibrahim Hamdy's delegation ("find the best solution and do it", no paid hardware). Bubblewrap stays the default. Whether the Podman backend isolates is shown by CI on a GitHub-hosted Linux runner only; it has not run on the dedicated analyzer host, which does not exist yet (ADR-018).

## Context
ADR-007 named a rootless OCI runner as the production target and left it unbuilt. The worker already isolates analysers with bubblewrap, and since the Docker worker the Compose stack runs that worker with seccomp, AppArmor and `/proc` masking switched off for that one service so bubblewrap can start. A host that cannot give bubblewrap user namespaces had no second option.

## Options considered
1. **Rootless Podman** (an OCI container, no daemon, no root). Free, in Ubuntu's archive and on GitHub's runners, so CI can test it. Isolation comes from user, mount, PID, IPC, UTS and network namespaces, dropped capabilities, a read-only root, cgroup limits, and the default seccomp profile and (where present) the host's LSM profile, which here are not relaxed.
2. **Rootful Docker or Podman.** Rejected: a daemon or process running as root is the larger blast radius, and the runner needs no root.
3. **gVisor (runsc) or Firecracker microVMs.** A stronger boundary (a user-space kernel, or a separate kernel), but they need a host with the right virtualisation support (Firecracker needs KVM, which GitHub's standard runners do not give) and operating effort. They are a hosting decision, so they wait for ADR-018 and cost money to try properly. Not built.
4. **Docker-in-Docker from the worker container.** Rejected: it needs a privileged inner daemon or a mounted host socket, which is the capability the sandbox exists to deny.

Chosen: option 1.

## Decision
- `analyzer-runtime/runner/runner.py` has two backends, `bwrap` (default) and `podman`. The operator picks one with `TRACEX_ANALYZER_BACKEND`. A request cannot choose, and an unknown value or a missing `podman` is a rejection, never a fallback to the other backend.
- Podman runs a **tool image** named by `TRACEX_ANALYZER_IMAGE` (`TRACEX_ANALYZER_IMAGE_TOOL_ROOT`, default `/opt/sg`, is where the tools sit inside it). The worker image from `backend/Dockerfile.worker` already holds Semgrep and OSV-Scanner there and can serve as that image. The image is never pulled at run time (`--pull=never`).
- The container gets: `--network=none`, `--read-only`, `--cap-drop=all`, `no-new-privileges`, the default rootless user mapping with `--user=0:0` (an image's own user, such as the worker image's `tracex`, would map to a sub-uid that cannot write the scratch directory; the container's root is the unprivileged host user, so the scratch directory is writable and nothing is root on the host; `--userns=keep-id` was tried first and fails on image files owned outside the user's subuid range, which Semgrep's wheel has), private `/tmp` and `/home` tmpfs mounts, the source and rules read-only, the scratch directory read-write, an environment made only of the profile and tool definition values, and the profile's limits: `--memory`, `--pids-limit`, `ulimit` for CPU seconds, open files, file size and processes, no core dumps, and a wall-clock `--timeout`. After a timeout the runner removes the container by name, because killing the Podman client does not stop it.
- Podman exiting 125 (Podman itself failed: no image, no user namespace, a bad option) is reported as `sandbox_failed`, not as a tool result.
- The result is the same shape as before plus a `backend` field.

## What differs from bubblewrap
- Podman has no `RLIMIT_AS` flag. The memory bound is the cgroup limit, which kills the process instead of failing its allocation, so a run that exceeds it ends `killed` or `failed`. Cgroup limits also need the host to delegate the memory and pids controllers to the user; where it does not, Podman may ignore them. The CI job shows what it does on a GitHub runner, and an operator has to check it on any other host.
- The tools run from the image, not from a host directory, so `tool_root` names a path inside the image.
- The container runtime is a larger piece of software than bubblewrap and has its own defaults; the choice between the two on a given host is the operator's.

## Consequences
- The `isolation` CI job runs the whole isolation suite a second time against Podman and runs a real Semgrep scan (the positive fixture must yield WK-001) in the worker image through Podman. No new CI job was added, so the eight required jobs are unchanged.
- The Docker stack is not changed: its worker still uses bubblewrap inside the container, with the relaxations recorded in `docs/foundation/docker.md`. Running Podman inside that container is not supported; using the Podman backend means running the worker on a host with Podman.
- Not decided and not built: gVisor, Firecracker, any dedicated analyzer host, and verification on that host. They cost money or hardware and stay with the product owner (ADR-018).
