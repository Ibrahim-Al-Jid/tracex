"""Worker-side tool dispatch. The worker names a registered tool; the isolated runner does the rest.

No arbitrary commands, no uploaded configs: a run is handed the rule directory the pipeline assembles from the
check folders the plan covers, one folder per check, and reads nothing else.
"""

from __future__ import annotations

import json
import logging
import os
import re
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
from tracex.intelligence.tools.registry import Registry
from tracex.modules.dependencies.lockfiles import is_lockfile

# How often the running tool is asked whether its run was cancelled. A cancel is noticed within this, and the check is
# one cheap read, so it is a second rather than a fraction of one.
POLL_SECONDS = 1.0

log = logging.getLogger(__name__)


#: The numbers of a failed tool run that are safe to log: they are counts and codes the runner measured, never text from
#: the tool or from the scanned source. Anything else the runner reports (its stderr tail above all) stays out.
FAILURE_FACT_KEYS = ("exit_code", "signal", "elapsed_ms", "peak_rss_kb", "uid_tasks", "core_exit")


#: What a failed tool's stderr was about, as a number from this fixed list (1 is the first entry, 0 means none matched or
#: there was no stderr). The runner's stderr is never logged; only the position of the first pattern it matches is, so a
#: failure that cannot be reproduced still says whether it was a timeout, memory, a file limit and so on.
STDERR_CLASSES = (
    r"time(d)? ?out",
    r"out of memory|memoryerror|cannot allocate|std::bad_alloc",
    r"too many open files|resource temporarily unavailable",
    r"permission denied|operation not permitted",
    r"no space left",
    r"no such file|not found",
    r"killed|terminated|interrupt",
    r"network|connection|resolve|ssl|certificate",
    r"fatal|crash|segmentation|core dumped|exception",
    r"invalid|parse|syntax|config",
    # The shapes a Semgrep run fails in that nothing above named. They come last because the first match wins: a line
    # saying "fatal error" already answers the question with class 9 and a line saying "timed out waiting" with class 1,
    # and moving these up would renumber every index already recorded in a log. What they add is a class for the
    # failures that used to report 0, which said only that the text matched nothing we knew.
    r"rpc subprocess failed",
    r"semgrep-core exited with",
    r"unexpected output",
    r"fatal error",
    r"can't start new thread|cannot start new thread",
    r"timed out waiting",
)
_STDERR_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in STDERR_CLASSES)

#: The phrasings Semgrep uses when its own child process dies with a code, and the code is the only part worth keeping.
#: The message itself can name a rule file or a path from the scanned repository, so only the integer is ever logged.
_CORE_EXIT_PATTERNS = (re.compile(r"semgrep-core exited with (\d{1,3})"), re.compile(r"exited with code (\d{1,3})"))


def stderr_class(stderr: object) -> int:
    """The 1-based position of the first STDERR_CLASSES pattern the text matches, or 0. Never the text itself."""
    if not isinstance(stderr, str) or not stderr:
        return 0
    return next((i for i, pat in enumerate(_STDERR_PATTERNS, 1) if pat.search(stderr)), 0)


def core_exit(stderr: object) -> int | None:
    """The exit code Semgrep's stderr names for its own child process, or None when it names none. Never the text."""
    if not isinstance(stderr, str) or not stderr:
        return None
    for pattern in _CORE_EXIT_PATTERNS:
        match = pattern.search(stderr)
        if match is not None:
            code = int(match.group(1))
            return code if 0 <= code <= 255 else None  # a process exit status is one byte; anything else is not one
    return None


#: The word Semgrep puts after "semgrep-core exited with" when it is not a number ("signal", "code", a signal name), and
#: the number after that word if there is one. Letters and digits only, 16 characters at most, so a path or a rule id
#: from the scanned source cannot be carried through: anything else is dropped.
_CORE_WORD = re.compile(r"semgrep-core exited with ([A-Za-z][A-Za-z0-9]{0,15})(?![A-Za-z0-9])(?:\W{1,3}(\d{1,3})(?!\d))?")
SAFE_WORD = re.compile(r"[A-Za-z0-9]{1,16}")


def core_exit_word(stderr: object) -> tuple[str, int | None] | None:
    """The bounded word after "semgrep-core exited with" and the small number after it, or None. Never other text."""
    if not isinstance(stderr, str) or not stderr:
        return None
    match = _CORE_WORD.search(stderr)
    if match is None:
        return None
    arg = int(match.group(2)) if match.group(2) is not None and int(match.group(2)) <= 255 else None
    return match.group(1).lower(), arg


_CORE_PHRASE = re.compile(r"semgrep-core exited with")


def core_exit_shape(stderr: object) -> dict[str, int]:
    """What follows "semgrep-core exited with" when it is neither a number nor a word: how much text follows it in the
    kept tail (capped at 255) and the class of the first character after it (0 end of text, 1 space, 2 line break,
    3 colon or other punctuation, 4 a digit, 5 a letter, 6 anything else). Numbers only; no text."""
    if not isinstance(stderr, str):
        return {}
    match = _CORE_PHRASE.search(stderr)
    if match is None:
        return {}
    rest = stderr[match.end():]
    first = rest[:1]
    kind = (0 if not first else 1 if first == " " else 2 if first in "\r\n" else 4 if first.isdigit() else 5 if first.isalpha()
            else 3 if first in ":;,.-!?()[]'\"" else 6)
    return {"core_exit_after_len": min(len(rest), 255), "core_exit_after_class": kind}


def failure_words(outcome: dict[str, Any]) -> dict[str, str]:
    """The one short word a failed run's stderr names for its child's end, under a fixed key, or nothing."""
    found = core_exit_word(outcome.get("stderr_tail"))
    return {"core_exit_word": found[0]} if found else {}


def failure_facts(outcome: dict[str, Any]) -> dict[str, int]:
    """The loggable facts of a failed run: only the allowed keys, only whole numbers (a string value is dropped)."""
    facts = {k: outcome[k] for k in FAILURE_FACT_KEYS if type(outcome.get(k)) is int}
    facts["stderr_class"] = stderr_class(outcome.get("stderr_tail"))
    code = core_exit(outcome.get("stderr_tail"))
    if code is not None:
        facts["core_exit"] = code
    found = core_exit_word(outcome.get("stderr_tail"))
    if found is not None and found[1] is not None:
        facts["core_exit_arg"] = found[1]
    if code is None and found is None:
        facts.update(core_exit_shape(outcome.get("stderr_tail")))  # neither a number nor a word followed the phrase
    limit = (outcome.get("limits") or {}).get("memory_bytes") if isinstance(outcome.get("limits"), dict) else None
    if type(limit) is int:
        facts["memory_limit"] = limit
    return facts


class ToolFailure(Exception):
    def __init__(self, status: str, detail: str = "", facts: dict[str, int] | None = None,
                 tool: str = "", words: dict[str, str] | None = None) -> None:
        super().__init__(status)
        self.status = status
        self.detail = detail
        self.facts = {k: v for k, v in (facts or {}).items() if type(v) is int}  # numbers only, whatever the caller passed
        #: The registered tool id, so a failed run's log line says which tool failed. A code from the registry, never
        #: text the tool or the scanned source produced.
        self.tool = tool
        #: Short letters-and-digits words (see ``failure_words``); anything that does not fit ``SAFE_WORD`` is dropped.
        self.words = {k: v for k, v in (words or {}).items() if isinstance(v, str) and SAFE_WORD.fullmatch(v)}


def failure_detail(outcome: dict[str, Any]) -> str:
    """The runner's own words for a failed run, or the numbers it measured when it gave none."""
    return str(outcome.get("error", ""))[:200] or (
        f"exit_code={outcome.get('exit_code')} signal={outcome.get('signal')} elapsed_ms={outcome.get('elapsed_ms')} "
        f"peak_rss_kb={outcome.get('peak_rss_kb')} memory_limit={outcome.get('limits', {}).get('memory_bytes')} "
        f"stderr_tail={str(outcome.get('stderr_tail', ''))[-400:]}")


def classify_failure(outcome: dict[str, Any], tool_id: str,
                     should_stop: Callable[[], bool] | None = None) -> Exception | None:
    """What a finished tool run means: nothing when it succeeded, a cancel when a stop asked for it, else a failure.

    The stop is asked first, and on purpose. A stop that landed while the tool was running is what ended the work, so
    the exit code the tool then reported is not a verdict on the tool: reading it as a failed tool turned a cancelled
    run into ``failed:tool_failed``, and the same stop ended one run cancelled and the next one failed depending on
    which of the two got there first.
    """
    if outcome.get("status") == "ok":
        return None
    if should_stop is not None and should_stop():
        return ToolCancelled()
    status = str(outcome.get("status"))
    if tool_id == "osv-scanner" and status == "failed":
        if outcome.get("exit_code") == 128:
            status = "no_dependency_versions"
        elif outcome.get("exit_code") == 127 and "extraction failed on specified lockfile" in str(outcome.get("stderr_tail", "")):
            status = "dependency_file_unreadable"
    return ToolFailure(status, failure_detail(outcome), failure_facts(outcome), tool_id, failure_words(outcome))


class ToolCancelled(Exception):
    """The run was cancelled while its tool was running. The tool has been stopped, nothing was published."""


@dataclass
class ToolResult:
    tool_id: str
    tool_version: str
    status: str
    elapsed_ms: int
    cpu_ms: int
    output_bytes: int
    observations: list[dict[str, Any]] = field(default_factory=list)
    scanned_paths: list[str] = field(default_factory=list)
    # Coverage limitations the tool reported without failing (see NON_FATAL_TOOL_ERRORS), one sentence each.
    notes: list[str] = field(default_factory=list)
    #: The config file the run used, repository-relative, when the tool declares one. A scan whose verdict a config
    #: shaped has to be able to name that config afterwards.
    config_path: str | None = None
    failure_reason: str | None = None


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
        proc.wait(timeout=5)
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


def resolve_config(reg: Registry, tool: dict[str, Any], checks: list[str] | None) -> tuple[str, str]:
    """The config file this run uses: which check's copy, and its path inside the sandbox.

    A tool that reads a config file names it (``config_file``), and every check the run covers holds its own copy in
    ``engine/checks/<id>/rules/``. One run gets one config, so the copies have to agree: no covered check declaring it
    is a refusal, and two checks declaring different files is a refusal too, because picking one would run a check
    under a config it did not ship. A run never falls back to a shared path.

    The path it returns is inside the sandbox, not in the repository. ``/work/rules`` is the mount:
    ``planning.assemble_rule_dir`` copies each covered check's rules into ``<dest>/<check_id>/``, and
    ``analyzer-runtime/runner/runner.py`` read-only binds that dest at ``/work/rules``, so what the tool opens is that
    check's own copy of the file.
    """
    name = tool.get("config_file")
    declared: list[tuple[str, str]] = []
    for check_id in sorted(set(checks or [])):
        rules = (reg.capabilities.get(check_id) or {}).get("rules") or {}
        if name in rules:
            declared.append((check_id, str(rules[name])))
    if not declared:
        raise ToolFailure("config_not_declared", tool=tool["id"], detail=f"no covered check declares {name}")
    digests = {digest for _, digest in declared}
    if len(digests) > 1:
        detail = ", ".join(f"{check_id}={digest}" for check_id, digest in declared)
        raise ToolFailure("config_conflict", tool=tool["id"],
                          detail=f"covered checks ship different {name}: {detail}")
    check_id, _digest = declared[0]
    return check_id, f"/work/rules/{check_id}/{name}"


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
            return ToolResult(tool_id, tool.get("version", "unknown"), "no_targets", 0, 0, 0)
        targets = None
    if mode in ("explicit_files", "lockfiles") and not targets:
        # nothing eligible: say so without starting the tool, never scan the whole tree instead
        return ToolResult(tool_id, tool.get("version", "unknown"), "no_targets", 0, 0, 0)
    config_check, config_path = "", ""
    if tool.get("config_file"):
        config_check, config_path = resolve_config(reg, tool, checks)
    runner = repo / "analyzer-runtime" / "runner" / "runner.py"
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
                if (rel.is_absolute() or ".." in rel.parts or source.name not in accepted or not is_lockfile(target)
                        or not _inside(snapshot_root, source) or source.is_symlink() or not source.is_file()):
                    raise ToolFailure("invalid_dependency_target", tool=tool_id)
                projected = source_dir / target
                projected.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, projected)
        json.dump(
            {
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
                "limits": {"wall_seconds": limits.analyzer_timeout_seconds, "memory_bytes": limits.analyzer_memory_bytes,
                           "max_processes": limits.analyzer_max_processes},
            },
            req,
        )
        req.flush()
        # The tool runs in its own process group and is polled, so a cancelled run stops the analysis instead of
        # waiting out the tool's wall clock: a cancel used to be noticed only after the tool had finished, which kept
        # the sandbox, the CPU and the memory busy for work nobody would read.
        proc = _start_runner(runner, req.name)
        deadline = time.monotonic() + limits.analyzer_timeout_seconds + 30
        stdout, _stderr = _poll_process(proc, should_stop, tool_id, deadline, limits.analyzer_timeout_seconds + 30)
        try:
            outcome = json.loads(stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise ToolFailure("runner_protocol_error", tool=tool_id) from exc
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
            data = json.loads(output.read_text(encoding="utf-8"))
            # The normaliser reads the report first: not every tool writes an object (gitleaks writes a list), and
            # asking a list for "errors" before the normaliser saw it turned every gitleaks run into invalid_output.
            observations, scanned = normalizer(data, tool)
            notes = _tool_error_notes(tool_id, data.get("errors")) if isinstance(data, dict) else []
        except (ValueError, OSError, AttributeError, KeyError, TypeError):
            raise ToolFailure("invalid_output", tool=tool_id) from None
        if mode == "source_tree":
            # A tree scanner is handed the whole snapshot, so the tree it was handed is what it read: coverage says
            # executed with every eligible file reviewed, never skipped, for a tool that actually ran.
            scanned = sorted(path.relative_to(snapshot_root).as_posix()
                             for path in snapshot_root.rglob("*") if path.is_file())
    return ToolResult(tool_id, outcome["tool_version"], "ok", outcome["elapsed_ms"], outcome["cpu_ms"],
                      outcome["output_bytes"], observations, scanned, notes,
                      config_path=(f"engine/checks/{config_check}/rules/{tool['config_file']}"
                                   if config_path else None))


# The only entries a tool may list in its "errors" without failing the scan: (tool, entry type, level). Each is a file
# the tool could not finish, and it is reported as a coverage limitation. Anything else in "errors" (another type, level
# "error" or no level, an entry that is not an object) fails the scan, as does a tool that exits non-zero, which is
# classified before the errors are read. Widening this set is a policy change and needs its own reasoning.
NON_FATAL_TOOL_ERRORS: frozenset[tuple[str, str, str]] = frozenset({
    ("semgrep", "PartialParsing", "warn"),
    ("semgrep", "Timeout", "warn"),
})


def _entry_type(entry: dict[str, Any]) -> str | None:
    kind = entry.get("type")
    if isinstance(kind, list) and kind:
        kind = kind[0]  # Semgrep writes some types as [name, details]
    return kind if isinstance(kind, str) else None


def _tool_error_notes(tool_id: str, errors: Any) -> list[str]:
    """The limitations for a tool's "errors" list, or ToolFailure when any entry is not explicitly non-fatal."""
    if not errors:
        return []
    if not isinstance(errors, list):
        raise ToolFailure("tool_reported_errors", "errors is not a list", tool=tool_id)
    notes: list[str] = []
    for entry in errors:
        kind = _entry_type(entry) if isinstance(entry, dict) else None
        if kind is None or (tool_id, kind, str(entry.get("level"))) not in NON_FATAL_TOOL_ERRORS:
            raise ToolFailure("tool_reported_errors", f"{len(errors)} errors", tool=tool_id)
        path = _strip_src(str(entry.get("path") or "an unknown file"))
        what = "could not be fully parsed" if kind == "PartialParsing" else "timed out in a rule"
        notes.append(f"{tool_id}: {path} {what}, so it was not fully analysed ({kind}, level {entry['level']})")
    return sorted(set(notes))


def _strip_src(path: str) -> str:
    return path[len("/work/src/"):] if path.startswith("/work/src/") else path


def _semgrep(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    return ([_normalize_semgrep(r) for r in data.get("results", [])],
            [_strip_src(p) for p in data.get("paths", {}).get("scanned", [])])


def _osv(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per (lockfile, package version, advisory group). Aliases of one advisory are one group."""
    observations: list[dict[str, Any]] = []
    scanned: list[str] = []
    for res in data.get("results", []):
        path = _strip_src(str(res.get("source", {}).get("path", "")))
        if "node_modules" in path.split("/"):
            continue  # vendored copies are not the project's own inventory
        scanned.append(path)
        for pkg in res.get("packages", []):
            info = pkg["package"]
            ecosystem = info["ecosystem"]
            if ecosystem not in ("npm", "PyPI"):
                continue
            vulns = {v["id"]: v for v in pkg.get("vulnerabilities", [])}
            for group in pkg.get("groups", []):
                ids = sorted(group.get("ids", []))
                if not ids or ids[0] not in vulns:
                    continue
                observations.append({
                    "kind": "dependency_advisory", "rule_id": f"osv.{ecosystem.lower()}.advisory-match",
                    "weakness_id": "WK-002",
                    "locator": {"path": path, "package": info["name"], "version": info["version"],
                                "ecosystem": info["ecosystem"], "advisory_id": ids[0]},
                    "identity": f"{info['ecosystem']}:{info['name']}@{info['version']}|{ids[0]}",
                    "payload": {"aliases": sorted(set(group.get("aliases", [])) - {ids[0]}),
                                "max_severity": group.get("max_severity")},
                })
    observations.sort(key=lambda o: (o["locator"]["path"], o["identity"]))
    return observations, sorted(set(scanned))


def _internal(data: dict[str, Any], tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    observations = [{"kind": "rule_match", "rule_id": r["check_id"], "weakness_id": None,
                     "locator": {"path": r["path"], "start_line": r["start"], "end_line": r["end"]}}
                    for r in data.get("results", [])]
    return observations, list(data.get("scanned", []))


def _gitleaks(data: Any, tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per reported secret, carrying where it is and which rule found it, and never the secret.

    Gitleaks reports a list rather than an object, and each entry carries the matched text, the secret and often the
    author and email from a commit. None of that reaches a finding: the locator is a path, a line range and the rule,
    and the payload is empty on purpose, so a secret cannot leave the sandbox inside an observation or a report. The
    tool is also run with --redact; this is the second lock on the same door.
    """
    if not isinstance(data, list):
        raise ToolFailure("tool_reported_unexpected_output", "gitleaks output is not a list", tool="gitleaks")
    observations: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry is not an object", tool="gitleaks")
        rule = entry.get("RuleID")
        path = entry.get("File")
        if not isinstance(rule, str) or not rule or not isinstance(path, str) or not path:
            raise ToolFailure("tool_reported_unexpected_output", "gitleaks entry has no rule or path", tool="gitleaks")
        # The rule a capability ships is namespaced by its tool: gitleaks reports `aws-access-token`, the registry knows
        # `gitleaks.aws-access-token`. An unprefixed id is an unregistered check, which the boundary drops, so a finding
        # would be found and never published. Trivy's normaliser writes its id the same way.
        rule_id = f"gitleaks.{rule}"
        observations.append({
            "kind": "secret_match", "rule_id": rule_id, "weakness_id": None,
            "locator": {"path": _strip_src(path), "start_line": entry.get("StartLine"),
                        "end_line": entry.get("EndLine")},
            "identity": f"{_strip_src(path)}|{rule_id}|{entry.get('StartLine')}",
            "payload": {},
        })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Gitleaks reports what it found, not what it read, so the scanned list is empty rather than guessed.
    return observations, []


def _trivy(data: Any, tool: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """One observation per failing misconfiguration, with the file and the lines the check read.

    Trivy's report carries the check id, a title, a severity and the cause metadata, and it can carry the lines it read.
    A finding needs the file, the check and the line: the lines themselves stay in the sandbox, because the point of the
    finding is that a person opens the file, not that the product republishes it. Only checks a capability ships map to
    a rule id; anything else keeps its own id and is dropped at the registry boundary, which is the existing rule for an
    unknown rule.
    """
    if not isinstance(data, dict):
        raise ToolFailure("tool_reported_unexpected_output", "trivy output is not an object", tool="trivy")
    observations: list[dict[str, Any]] = []
    for result in data.get("Results") or []:
        if not isinstance(result, dict):
            raise ToolFailure("tool_reported_unexpected_output", "trivy result is not an object", tool="trivy")
        target = _strip_src(str(result.get("Target", "")))
        for found in result.get("Misconfigurations") or []:
            if not isinstance(found, dict) or found.get("Status") != "FAIL":
                continue
            check = found.get("ID")
            if not isinstance(check, str) or not check or not target:
                raise ToolFailure("tool_reported_unexpected_output", "trivy finding has no check or target", tool="trivy")
            cause = found.get("CauseMetadata") or {}
            observations.append({
                "kind": "misconfiguration", "rule_id": (tool.get("check_ids") or {}).get(check, f"trivy.{check.lower()}"),
                "weakness_id": None,
                "locator": {"path": target, "start_line": cause.get("StartLine"), "end_line": cause.get("EndLine")},
                "identity": f"{target}|{check}|{cause.get('StartLine')}",
                "payload": {"check": check, "title": found.get("Title"), "severity": found.get("Severity")},
            })
    observations.sort(key=lambda o: (o["locator"]["path"], str(o["locator"]["start_line"]), o["rule_id"]))
    # Trivy lists the files it found something in, not the files it read, so the scanned list stays empty.
    return observations, []


# One normalizer per registered tool: raw tool output -> (observations, scanned paths). The pipeline never sees raw output.
NORMALIZERS: dict[str, Callable[[Any, dict[str, Any]], tuple[list[dict[str, Any]], list[str]]]] = {
    "semgrep": _semgrep, "osv-scanner": _osv, "internal-checks": _internal, "gitleaks": _gitleaks, "trivy": _trivy,
}


def _normalize_semgrep(result: dict[str, Any]) -> dict[str, Any]:
    check_id = result["check_id"]
    rule_id = check_id[check_id.index("tracex."):] if "tracex." in check_id else check_id
    path = result["path"]
    if path.startswith("/work/src/"):
        path = path[len("/work/src/"):]
    return {
        "kind": "rule_match",
        "rule_id": rule_id,
        "weakness_id": result.get("extra", {}).get("metadata", {}).get("weakness_id"),
        "locator": {"path": path, "start_line": result["start"]["line"], "end_line": result["end"]["line"]},
    }
