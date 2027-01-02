"""Running one registered tool in the isolated runner: the request, the subprocess and its cancellation.

The worker names a tool the registry knows; this module starts the runner, watches the process, notices a cancel and
hands the runner's answer to the normalizer for that tool. It never builds a command from anything but the registry.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from tracex.core.limits import Limits, repo_root
from tracex.deterministic.catalog import Registry
from tracex.deterministic.dispatch.failure import (
    ToolCancelled,
    ToolFailure,
    classify_failure,
)
from tracex.deterministic.dispatch.normalizers import NORMALIZERS, AccountingBroken, _tool_error_notes
from tracex.deterministic.dispatch.status import ToolStatus
from tracex.deterministic.vocabulary import is_lockfile
from tracex.infrastructure.observability.redaction import redact_shapes

# How often the running tool is asked whether its run was cancelled. A cancel is noticed within this, and the check is
# one cheap read, so it is a second rather than a fraction of one.
POLL_SECONDS = 1.0

log = logging.getLogger(__name__)


@dataclass
class ToolResult:
    tool_id: str
    tool_version: str
    status: str
    elapsed_ms: int
    cpu_ms: int
    output_bytes: int
    observations: list[dict[str, Any]] = field(default_factory=list)
    #: What the tool reported reading, or ``None`` when it does not report a read set. Coverage treats the two
    #: differently: an empty list is a tool that read nothing, and None is a tool nobody can ask (ERR-01).
    scanned_paths: list[str] | None = None
    # Coverage limitations the tool reported without failing (see NON_FATAL_TOOL_ERRORS), one sentence each.
    notes: list[str] = field(default_factory=list)
    #: The config file the run used, repository-relative, when the tool declares one. A scan whose verdict a config
    #: shaped has to be able to name that config afterwards. Set when the run resolved exactly one file; a tool run once
    #: per distinct config leaves this None and names each check's own file in ``config_paths``.
    config_path: str | None = None
    #: Which check ran under which config file, repository-relative, for a tool that reads a config file. A check ships
    #: its own copy, so the file is the check's, not the run's.
    config_paths: dict[str, str] = field(default_factory=dict)
    #: The check ids the tool reported on at all, failed or passed, when it names them (trivy does, and no other tool
    #: does). It is what lets the static stage tell a check that passed from one the tool never mentioned: a check
    #: nobody reported is not evidence of a clean file, and calling it executed publishes a run that did not happen
    #: (ERR-14). Empty means the tool does not report per check, and then nothing is inferred from it.
    checks_seen: frozenset[str] = frozenset()
    #: Whether the tool's output carries per-check verdicts at all, so an empty reported set from such a tool is read as
    #: "it named none" rather than as "it does not report per check" (ERR-14).
    reports_checks: bool = False
    #: Whether this result carries per-check verdicts at all - a passed check as well as a failed one. A tool that
    #: reports findings only has nothing to say about the checks it did not flag, and one that names verdicts has
    #: said something about every check it does not name: nothing. The two are different contracts, so the
    #: difference is declared here rather than inferred from how many ids one run happened to produce (ERR-14).
    names_verdicts: bool = False
    failure_reason: str | None = None
    #: What the tool itself wrote, scrubbed and bounded, for the record a disputed finding needs. The pipeline stores it
    #: and the diagnostics route serves it; it is never parsed again.
    raw_output: str | None = None
    #: The SHA-256 of the output as the tool wrote it, taken before the scrub and the cut above (IMP-21). It is what a
    #: disputed finding is checked against once the redacted, bounded record is all that is kept, and it is not derived
    #: from that record or from the stored-bytes digest beside it on the row. Null means there is no single output to
    #: name: a tool invoked once per config has its invocations merged, and a merged result carries no raw output.
    untruncated_output_digest: str | None = None


def _stop(proc: subprocess.Popen[str]) -> None:
    """Stop the runner and whatever it started: it is the head of its own process group, so its children go with it."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        return
    try:
        # The sandbox stops its own session and, for Podman, waits up to 30s for container removal.
        proc.wait(timeout=35 if os.environ.get("TRACEX_ANALYZER_BACKEND") == "podman" else 5)
    except subprocess.TimeoutExpired:
        if hasattr(os, "killpg"):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()


def _inside(root: str | Path, path: Path) -> bool:
    """Whether ``path`` resolves to something inside ``root``. A link out of the output directory is not."""
    try:
        return Path(path).resolve().is_relative_to(Path(root).resolve())
    except OSError:  # a link that cannot be resolved is not one to read through
        return False


def _stop_asked(should_stop: Callable[[], bool] | None, tool_id: str) -> bool:
    """Whether a stop was asked for. A check that fails is not a stop.

    The pipeline's check is a database read, so a transient error there used to leave this loop as an exception with the
    sandbox still running. A check that cannot answer keeps the tool running to its own limits and says so in the log;
    it never decides the run's state.
    """
    if should_stop is None:
        return False
    try:
        return should_stop()
    except Exception:  # noqa: BLE001 - a check that cannot answer is not a stop
        log.warning("the stop check failed for tool %s; treating it as not stopped", tool_id, exc_info=True)
        return False


def _poll_process(proc: subprocess.Popen[str], should_stop: Callable[[], bool] | None, tool_id: str,
                  deadline: float, timeout_seconds: float) -> tuple[str, str]:
    """Wait for the runner, stopping it when a stop is asked for, and never leave it running when this raises.

    The runner is a sandboxed process group of its own. An exception on the way out of the wait would leave it running
    to its own wall limit with nobody reading its output, so anything raised here stops it first.
    """
    try:
        while True:
            try:
                return proc.communicate(timeout=POLL_SECONDS)
            except subprocess.TimeoutExpired:
                if _stop_asked(should_stop, tool_id):
                    _stop(proc)
                    proc.communicate()
                    raise ToolCancelled() from None
                if time.monotonic() >= deadline:
                    _stop(proc)
                    proc.communicate()
                    raise subprocess.TimeoutExpired(proc.args, timeout_seconds) from None
    except BaseException:
        _stop(proc)
        raise


def poll_or_timeout(proc: subprocess.Popen[str], should_stop: Callable[[], bool] | None, tool_id: str,
                    deadline: float, timeout_seconds: float) -> tuple[str, str]:
    """Wait for the runner, and answer the dispatcher's own deadline with the one condition it means.

    The dispatcher stops a run that outlives its wall clock. That is the same condition the runner reports as
    ``timeout`` when its own timer fires first, so it gets the same status and the same public reason
    (``tool_timeout``) instead of escaping as a subprocess exception, which nothing caught and which read as an
    internal error (ERR-10).
    """
    try:
        return _poll_process(proc, should_stop, tool_id, deadline, timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        raise ToolFailure("timeout", tool=tool_id, facts={"wall_seconds": int(timeout_seconds)}) from exc


def adapt_output(normalizer: Any, data: Any, tool: dict[str, Any], tool_id: str) -> Any:
    """Run one tool's normaliser and answer what a broken answer from it means for the run.

    A normaliser that cannot make the tool's own count add up raises ``AccountingBroken``, which is the tool's report
    disagreeing with itself rather than a bug in the pipeline. It used to escape as an unhandled error, so the run read
    as `internal_error`: the customer was told something went wrong on our side, and coverage recorded no failed tool.
    It is a failed tool run with a code of its own, named against the tool that produced the report.
    """
    try:
        return normalizer(data, tool)
    except AccountingBroken as exc:
        raise ToolFailure("output_accounting_broken", detail=str(exc), tool=tool_id) from exc


#: The request contract this dispatcher speaks, and the runner refuses anything else. A request carries it explicitly so
#: a runner from another release answers a refusal rather than reading a shape it does not know (IMP-20).
RUNNER_REQUEST_VERSION = 1

#: The fields a successful reply must carry, and the type each one has: the dispatcher reads every one of them.
OK_REPLY_FIELDS = (("tool_version", str), ("elapsed_ms", int), ("cpu_ms", int), ("output_bytes", int))


def runner_reply(stdout: str, tool_id: str) -> dict[str, Any]:
    """The runner's last line as a reply this dispatcher can read, or a protocol failure.

    The runner writes one JSON object and nothing else. A reply that is empty, truncated, not an object, or missing a
    field a successful run must carry means the runner and the dispatcher disagree about the protocol. That is a failed
    tool run with a code of its own; it used to escape as a ``KeyError`` on the first field read, which nothing caught,
    so the run reported ``internal_error`` and the customer was told something went wrong on our side (ERR-28).
    """
    lines = [line for line in stdout.strip().splitlines() if line.strip()]
    try:
        reply = json.loads(lines[-1]) if lines else None
    except json.JSONDecodeError as exc:
        raise ToolFailure("runner_protocol_error", tool=tool_id) from exc
    if not isinstance(reply, dict) or not isinstance(reply.get("status"), str):
        raise ToolFailure("runner_protocol_error", tool=tool_id)
    if reply["status"] == "ok":
        wrong = [name for name, kind in OK_REPLY_FIELDS if type(reply.get(name)) is not kind]
        if wrong:
            # Counted, not named: the count is what says how far the reply got, and the fields are ours.
            raise ToolFailure("runner_protocol_error", tool=tool_id, facts={"missing_reply_fields": len(wrong)})
    return reply


def _start_runner(runner: Path, request_name: str) -> subprocess.Popen[str]:
    """Start the sandbox runner, with one bounded retry if the start itself fails.

    A start that fails is not the tool failing: it is the host refusing a process (no room to fork, a temporary resource
    shortage, a sandbox that would not come up). One retry covers the transient case; a second failure is
    ``sandbox_unavailable``, which maps to ``tool_unavailable`` and still fails the review, because SEC-010 says a
    review never reports coverage it does not have. The retry never applies to a tool that started and then failed.
    """
    last: OSError | None = None
    for attempt in (1, 2):
        try:
            return subprocess.Popen(  # noqa: S603  (fixed interpreter and runner path, request via file)
                [sys.executable, str(runner), "--request", request_name], stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
        except OSError as exc:  # noqa: PERF203  (two attempts, the retry is the point)
            last = exc
            log.warning("sandbox start failed: attempt=%d errno=%s", attempt, exc.errno)
    facts = {"attempts": 2}
    if last is not None and isinstance(last.errno, int):
        facts["errno"] = last.errno
    raise ToolFailure("sandbox_unavailable", facts=facts)


def config_groups(reg: Registry, tool: dict[str, Any], checks: list[str] | None) -> list[list[str]]:
    """The covered checks split by the config each ships, in a stable order: one group per distinct config file.

    A tool that reads a config file names it (``config_file``), and every check that reads it holds its own copy in
    ``catalog/checks/<id>/rules/``. One invocation carries one config, so a run that covers checks shipping different
    copies is invoked once per distinct copy: each check then runs under the file it shipped, and no check is run under
    another check's config. A tool that reads no config file is one group holding everything it covers.

    The order is by digest, so the same covered set always splits the same way and a resumed or repeated run resolves
    the same invocation list.
    """
    name = tool.get("config_file")
    if not name:
        return [sorted(set(checks or []))]
    by_digest = _declared_by_digest(reg, tool, checks)
    if not by_digest:
        raise ToolFailure("config_not_declared", tool=tool["id"], detail=f"no covered check declares {name}")
    return [by_digest[digest] for digest in sorted(by_digest)]


def _declared_by_digest(reg: Registry, tool: dict[str, Any], checks: list[str] | None) -> dict[str, list[str]]:
    """The checks that declare the tool's config file, grouped by the digest of the copy each one ships."""
    name = tool.get("config_file")
    by_digest: dict[str, list[str]] = {}
    for check_id in sorted(set(checks or [])):
        rules = (reg.capabilities.get(check_id) or {}).get("rules") or {}
        if name in rules:
            by_digest.setdefault(str(rules[name]), []).append(check_id)
    return by_digest


def resolve_config(reg: Registry, tool: dict[str, Any], checks: list[str] | None) -> tuple[str, str]:
    """The one config file a single invocation uses: which check's copy, and its path inside the sandbox.

    The stage does not ask this of a set of checks that disagree: it splits them with :func:`config_groups` and invokes
    the tool once per group. This function is the single-invocation view of the same question, so it refuses rather than
    choosing when the covered checks ship different copies, and it is what a caller that runs one invocation uses.

    The path it returns is inside the sandbox, not in the repository. ``/work/rules`` is the mount:
    ``applicability.assemble_rule_dir`` copies each covered check's rules into ``<dest>/<check_id>/``, and
    ``sandbox/runner/runner.py`` read-only binds that dest at ``/work/rules``, so what the tool opens is that
    check's own copy of the file.
    """
    name = tool.get("config_file")
    by_digest = _declared_by_digest(reg, tool, checks)
    if not by_digest:
        raise ToolFailure("config_not_declared", tool=tool["id"], detail=f"no covered check declares {name}")
    if len(by_digest) > 1:
        detail = ", ".join(f"{check_id}={digest}" for digest, group in sorted(by_digest.items()) for check_id in group)
        raise ToolFailure("config_conflict", tool=tool["id"],
                          detail=f"covered checks ship different {name}: {detail}")
    check_id = next(iter(by_digest.values()))[0]
    return check_id, f"/work/rules/{check_id}/{name}"


def merge_results(results: list[ToolResult]) -> ToolResult:
    """One tool's invocations, one per config, as the single result the stage records.

    A tool run once per distinct config reports separately each time: the observations are the union of what each
    invocation found, the read set is the union of what each one read, and the timings are sums, so the coverage record
    describes the tool's whole run. If any invocation failed the tool failed, because a run that could not complete one
    of its configs has not read the tree under it, and publishing the other invocations' findings as a complete run
    would say it had.

    The merged result carries no raw output and no digest of one: several invocations are several outputs, and a row
    that named one digest would say the tool wrote something it did not (IMP-21).
    """
    first = results[0]
    failed = next((res for res in results if res.failure_reason is not None), None)
    # One invocation that does not report a read set leaves the whole tool without one: the union of "these files" and
    # "nobody can say" is not a read set, and a partial answer would read as the complete one (ERR-01).
    reads = [res.scanned_paths for res in results]
    merged_reads = (None if any(paths is None for paths in reads)
                    else sorted({path for paths in reads if paths is not None for path in paths}))
    paths = {check_id: path for res in results for check_id, path in res.config_paths.items()}
    distinct = sorted(set(paths.values()))
    return ToolResult(
        first.tool_id, first.tool_version, "failed" if failed is not None else first.status,
        sum(res.elapsed_ms for res in results), sum(res.cpu_ms for res in results),
        sum(res.output_bytes for res in results),
        observations=[obs for res in results for obs in res.observations],
        scanned_paths=merged_reads,
        notes=sorted({note for res in results for note in res.notes}),
        # Every invocation's checks, so a tool run once per config reports what all of them saw (ERR-14).
        checks_seen=frozenset(check for res in results for check in res.checks_seen),
        reports_checks=any(res.reports_checks for res in results),
        names_verdicts=any(getattr(res, "names_verdicts", False) for res in results),
        config_path=distinct[0] if len(distinct) == 1 else None, config_paths=paths,
        failure_reason=failed.failure_reason if failed is not None else None)


def runner_limits(limits: Limits) -> dict[str, int]:
    """The limits one run hands the sandbox, named the way the runner reads them.

    All five are the configured limits, so a value in ``configs/limits.json`` is the value the sandbox enforces. The
    runner reports ``output_too_large`` when a result file passes ``max_output_bytes`` or the scratch space passes
    ``scratch_bytes``, and that status becomes a refusal naming the limit rather than a scan that read nothing.
    """
    return {"wall_seconds": limits.analyzer_timeout_seconds, "memory_bytes": limits.analyzer_memory_bytes,
            "max_processes": limits.analyzer_max_processes, "scratch_bytes": limits.analyzer_scratch_bytes,
            "max_output_bytes": limits.analyzer_max_output_bytes}


def record_of(text: str, limit: int) -> str:
    """The tool's own output as it may be kept: scrubbed of secret shapes, and cut at the byte limit.

    A tool echoes matched source lines, and a matched line can hold a key. The record is for a reader defending or
    disputing a finding, so it has to survive that reader, and it must not become a second copy of a secret the scan
    redacted elsewhere.
    """
    scrubbed, _count = redact_shapes(text)
    encoded = scrubbed.encode("utf-8")
    if len(encoded) <= limit:
        return scrubbed
    cut = encoded[:limit].decode("utf-8", "ignore")
    return cut + f"\n[truncated at {limit} bytes]"


def run_registered_tool(
    reg: Registry, tool_id: str, snapshot_root: Path, tool_root: Path, limits: Limits,
    repo: Path | None = None, targets: list[str] | None = None,
    should_stop: Callable[[], bool] | None = None, rules_dir: Path | None = None,
    checks: list[str] | None = None,
) -> ToolResult:
    repo = repo or repo_root()
    if tool_id not in reg.tools:
        raise ToolFailure("unregistered_tool")
    tool = reg.tools[tool_id]
    mode = tool.get("target_mode")
    if mode == "lockfiles" and targets is None:
        targets = sorted(path.relative_to(snapshot_root).as_posix() for path in snapshot_root.rglob("*")
                         if is_lockfile(path.relative_to(snapshot_root).as_posix()) and path.is_file())
    if mode == "source_tree":
        # A tree scanner reads every file in the snapshot, so there are no targets to name and no list to keep short.
        # An empty snapshot is still nothing to scan, and the tool is not started for it.
        if not any(path.is_file() for path in snapshot_root.rglob("*")):
            return ToolResult(tool_id, tool.get("version", "unknown"), ToolStatus.NO_TARGETS, 0, 0, 0, scanned_paths=[])
        targets = None
    if mode in ("explicit_files", "lockfiles") and not targets:
        # nothing eligible: say so without starting the tool, never scan the whole tree instead
        return ToolResult(tool_id, tool.get("version", "unknown"), ToolStatus.NO_TARGETS, 0, 0, 0, scanned_paths=[])
    config_check, config_path = "", ""
    if tool.get("config_file"):
        config_check, config_path = resolve_config(reg, tool, checks)
    runner = repo / "sandbox" / "runner" / "runner.py"
    with ExitStack() as stack:
        out_dir = stack.enter_context(tempfile.TemporaryDirectory(prefix="tx-out-"))
        req = stack.enter_context(tempfile.NamedTemporaryFile("w", suffix=".json"))
        source_dir = snapshot_root
        if mode == "lockfiles":
            # A scanner's own file reads (such as a requirements include) can only see the selected inputs.
            source_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="tx-deps-")))
            accepted = set(tool["accepted_lockfiles"])
            for target in targets or []:
                source = snapshot_root / target
                rel = PurePosixPath(target)
                # The authority on what a scanner may be handed is the scanner's own accepted list, not the
                # inventory vocabulary: the two answer different questions, and go.mod is where they disagree. The
                # Go scanner is pointed at go.mod and reads the versions from the go.sum beside it, which is measured
                # in the tool record, while the inventory reads go.sum and has no parser for go.mod. Asking the
                # inventory here rejected the one target the Go capability can work on, and the capability failed
                # before its tool ever started.
                if (rel.is_absolute() or ".." in rel.parts or source.name not in accepted
                        or not _inside(snapshot_root, source) or source.is_symlink() or not source.is_file()):
                    raise ToolFailure("invalid_dependency_target", tool=tool_id)
                projected = source_dir / target
                projected.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, projected)
        json.dump(
            {
                "request_version": RUNNER_REQUEST_VERSION,
                "profile": tool["profile"], "tool_id": tool_id, "source_dir": str(source_dir),
                # No fallback to a folder in the repository: the pipeline assembles the rule directory from the checks
                # the run covers and hands it in. A tool that reads /work/rules and is given none fails in the sandbox
                # instead of scanning a directory that no longer exists, so a run cannot come back clean having read
                # nothing.
                "rules_dir": str(rules_dir) if rules_dir is not None else "", "output_dir": out_dir,
                "tool_root": str(tool_root), "targets": targets,
                # The one config this run hands the tool, resolved from the checks it covers. The runner substitutes it
                # into argv; a definition asking for a placeholder the runner does not know fails when it is loaded.
                "args": {"{config}": config_path} if config_path else {},
                "limits": runner_limits(limits),
            },
            req,
        )
        req.flush()
        # The tool runs in its own process group and is polled, so a cancelled run stops the analysis instead of
        # waiting out the tool's wall clock: a cancel used to be noticed only after the tool had finished, which kept
        # the sandbox, the CPU and the memory busy for work nobody would read.
        proc = _start_runner(runner, req.name)
        deadline = time.monotonic() + limits.analyzer_timeout_seconds + 30
        stdout, _stderr = poll_or_timeout(proc, should_stop, tool_id, deadline, limits.analyzer_timeout_seconds + 30)
        outcome = runner_reply(stdout, tool_id)
        # A run that a stop asked to end is cancelled, whatever the tool's exit code says: see classify_failure.
        failed = classify_failure(outcome, tool_id, should_stop)
        if failed is not None:
            if isinstance(failed, ToolFailure):
                # Logged here, at the one place every caller goes through, so a failure that no pipeline logs (a test, a
                # later caller) still leaves its numbers and its one short word. Numbers and a bounded word only.
                log.error("tool failed: tool=%s status=%s facts=%s words=%s", tool_id, failed.status, failed.facts, failed.words)
            raise failed
        output = Path(out_dir) / tool["output_file"]
        # The tool fills out_dir and this process reads what it wrote, so a link there is the tool choosing a file for
        # the worker to read. The sandbox cannot read a host file it points at, but the worker can, and it would hand
        # the contents on as the tool's output; a fresh output directory has no legitimate link in it.
        if output.is_symlink() or not _inside(out_dir, output):
            raise ToolFailure("unsafe_output", tool=tool_id)
        if not output.is_file():
            raise ToolFailure("missing_output")
        normalizer = NORMALIZERS.get(tool_id)
        if normalizer is None:
            raise ToolFailure("no_normalizer")  # a registered tool without a normalizer must fail loudly, never publish nothing
        try:
            # One capture of the output file, read once: two reads of one path are two snapshots, and this is the last
            # moment the file exists at all, because the directory it sits in is temporary. The digest is of these
            # bytes exactly - a digest over the text would follow the reader rather than the output, because reading a
            # file as text translates line endings - and the text is derived from the same bytes with the translation
            # reading as text would have done, so neither reading can disagree with the other.
            raw_bytes = output.read_bytes()
            full_output_digest = hashlib.sha256(raw_bytes).hexdigest()
            raw_text = raw_bytes.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            data = json.loads(raw_text)
            # The normaliser reads the report first: not every tool writes an object (gitleaks writes a list), and
            # asking a list for "errors" before the normaliser saw it turned every gitleaks run into invalid_output.
            adapted = adapt_output(normalizer, data, tool, tool_id)
            observations, scanned = adapted.observations, adapted.scanned
            notes = _tool_error_notes(tool_id, data.get("errors")) if isinstance(data, dict) else []
        except (ValueError, OSError, AttributeError, KeyError, TypeError):
            raise ToolFailure("invalid_output", tool=tool_id) from None
    relative = f"catalog/checks/{config_check}/rules/{tool['config_file']}" if config_path else None
    return ToolResult(tool_id, outcome["tool_version"], ToolStatus.OK, outcome["elapsed_ms"], outcome["cpu_ms"],
                      outcome["output_bytes"], observations, scanned, notes, checks_seen=adapted.checks_seen,
                      reports_checks=adapted.reports_checks, names_verdicts=adapted.names_verdicts,
                      config_path=relative,
                      config_paths={config_check: relative} if relative else {},
                      raw_output=record_of(raw_text, limits.analyzer_max_output_bytes),
                      untruncated_output_digest=full_output_digest)


# The only entries a tool may list in its "errors" without failing the scan: (tool, entry type, level). Each is a file
# the tool could not finish, and it is reported as a coverage limitation. Anything else in "errors" (another type, level
# "error" or no level, an entry that is not an object) fails the scan, as does a tool that exits non-zero, which is
# classified before the errors are read. Widening this set is a policy change and needs its own reasoning.

