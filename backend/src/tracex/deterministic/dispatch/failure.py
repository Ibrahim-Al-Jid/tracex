"""The vocabulary a failed tool run is described in: statuses, classes and the facts that may be logged.

Nothing here is text from the tool or from the scanned source. A failure is a fixed status, a number from a fixed list,
and bounded integers the runner measured, so a run that cannot be reproduced still says what it was.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from tracex.deterministic.dispatch.status import ToolStatus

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
    if outcome.get("status") == ToolStatus.OK:
        return None
    if should_stop is not None and should_stop():
        return ToolCancelled()
    status = str(outcome.get("status"))
    if status == ToolStatus.REJECTED:
        # The runner refused the request before any tool started: a bad request, a missing profile, a host that cannot
        # sandbox. That is the tool being unavailable, not a tool that failed and not our internal error, and the public
        # reason table already has a word for it. The reply keeps its own word "rejected" on the wire (ERR-10).
        status = ToolStatus.SANDBOX_FAILED
    if tool_id == "osv-scanner" and status == "failed":
        if outcome.get("exit_code") == 128:
            status = "no_dependency_versions"
        elif outcome.get("exit_code") == 127 and "extraction failed on specified lockfile" in str(outcome.get("stderr_tail", "")):
            status = "dependency_file_unreadable"
    return ToolFailure(status, failure_detail(outcome), failure_facts(outcome), tool_id, failure_words(outcome))


class ToolCancelled(Exception):
    """The run was cancelled while its tool was running. The tool has been stopped, nothing was published."""


NON_FATAL_TOOL_ERRORS: frozenset[tuple[str, str, str]] = frozenset({
    ("semgrep", "PartialParsing", "warn"),
    ("semgrep", "Timeout", "warn"),
    # The flow checks parse Python themselves, and a file they cannot parse is a file they did not read. It is the same
    # meaning semgrep's entry carries, for the same reason: the tool finished, one file did not, and the report names it
    # as a limitation instead of publishing a scan that silently reviewed nothing there.
    ("flow-checks", "PartialParsing", "warn"),
})
