"""Structured JSON logs with redaction and correlation IDs.

Never log API keys, source snippets, raw prompts or raw tool results (Blueprint 06). Redaction is a
safety net on top of "do not pass these to the logger", not a substitute for it. It has three layers:
sensitive field names, known secret shapes, and exact values that a caller has declared protected for
as long as they are in memory (``protect``: a provider key, a prompt). The last layer is the only one
that catches a value of a shape nobody listed, so it is what the model gateway uses for the key it just
read and for the request it is dispatching. The whole serialised line is scrubbed once more, so a value
that reached the record through an object's ``str()`` is covered as well.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import threading
import traceback
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from tracex.infrastructure.observability.redaction import (  # noqa: E402
    REDACTED,
    SENSITIVE_KEYS,
    SENSITIVE_VALUES,
    redact_shapes,
)

__all__ = ["REDACTED", "SENSITIVE_KEYS", "SENSITIVE_VALUES"]

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

# A protected value shorter than this is not scrubbed: replacing a three-letter string would mangle every
# line, and no key or prompt is that short. The model layer never protects anything shorter.
MIN_PROTECTED_LENGTH = 8

_protected_lock = threading.Lock()
#: value -> (how many blocks hold it, the forms derived from it). Both are released when the last block holding the
#: value ends, so nothing derived from a protected value outlives the protection that asked for it.
_protected: dict[str, tuple[int, tuple[str, ...]]] = {}


class _Protection:
    """One block's protection: what it derived, and its release when the block ends.

    The lifecycle is stated exactly, because the lifecycle is what is bounded here.

    A block opens once: a second entry, or an entry after the block has ended, raises rather than opening a second
    protection over the same object.

    Before the block opens, this object holds one reference to each string its caller passed, and derives nothing from
    it: no form of the value exists yet, so an object that is created and never entered retains nothing beyond the
    caller's own strings. When the block opens, the forms of each value are derived once, because deriving them per
    line would rebuild them for every line written during a call and a long value would then cost its own length on
    every line. While the block is open the registry holds the forms and this object holds them too. When the block
    ends, on the normal path or the exceptional one, the registry entry is deleted once the last holder of that value
    has ended, and this object drops both its copy of the forms and its reference to the caller's strings, so a
    finished block retains neither.
    """

    __slots__ = ("_values", "_held", "_state")

    def __init__(self, values: tuple[str, ...]) -> None:
        self._values = values
        self._held: list[tuple[str, tuple[str, ...]]] = []
        self._state = "fresh"

    def __enter__(self) -> None:
        if self._state != "fresh":
            raise RuntimeError("a protection block can be entered once, and this one has been")
        self._state = "open"
        try:
            held = [(value, _build_forms(value)) for value in self._values]
        except BaseException:
            # Nothing was registered, and the caller's strings are dropped here rather than held by an object whose
            # block never opened: there is no __exit__ to do it for us.
            self._values = ()
            self._state = "closed"
            raise
        with _protected_lock:
            for value, forms in held:
                count, held_forms = _protected.get(value, (0, forms))
                _protected[value] = (count + 1, held_forms)
        self._held = held
        return None

    def __exit__(self, *exc_info: object) -> None:
        held = self._held
        self._held = []
        self._values = ()
        self._state = "closed"
        with _protected_lock:
            for value, _forms in held:
                count, held_forms = _protected.get(value, (0, ()))
                if count <= 1:
                    _protected.pop(value, None)
                else:
                    _protected[value] = (count - 1, held_forms)


def protect(*values: str | None) -> _Protection:
    """Scrub these exact values from every log line written while the block runs.

    A value is counted, not just listed, so two requests that protect the same string do not unprotect it
    for each other when the first one finishes. Values too short to scrub safely are ignored. Between this call and
    the block opening, the result holds one reference to each value and no form of it; the forms are derived once,
    when the block opens, and are released with it, so no module-level cache of them survives a call.
    """
    return _Protection(tuple(v for v in values if v and len(v) >= MIN_PROTECTED_LENGTH))


def _build_forms(value: str) -> tuple[str, ...]:
    """The ways a value can appear in a line: as is, JSON-escaped, as a Python repr, and the repr JSON-escaped.

    The last two are what an object holding the value looks like after ``str()`` and then serialisation. Every form is
    at least as long as the value it came from, which is what ``scrub`` relies on to skip a value that cannot fit in
    the text it is scrubbing. At most ten forms are built, before duplicates are removed.
    """
    plain = value.encode("unicode_escape").decode("ascii", "backslashreplace")
    reprs = {repr(value)[1:-1], plain, plain.replace("'", "\\'"), plain.replace('"', '\\"')}
    forms = [value, json.dumps(value)[1:-1], *reprs, *(json.dumps(r)[1:-1] for r in reprs)]
    return tuple(sorted(set(forms), key=len, reverse=True))


def _targets() -> list[tuple[int, tuple[str, ...]]]:
    """A snapshot of the protected values as (length, forms), longest value first.

    Longest first, so a protected value that contains another one is removed whole. Taking a snapshot keeps the lock
    out of the search below: a line is scrubbed against the values held when it started, and a block that ends while a
    line is being written cannot change what that line is scrubbed with.
    """
    with _protected_lock:
        # Sorted by length alone and stably, so values of the same length are searched in the order they were
        # protected, exactly as before. Sorting on the forms as a tie-break would change which of two overlapping
        # equal-length values is replaced first, and so change the text left behind.
        return sorted(
            ((len(value), forms) for value, (_count, forms) in _protected.items()),
            key=lambda target: target[0],
            reverse=True,
        )


def scrub(text: str, extra: Iterable[str] = ()) -> str:
    """Remove the known secret shapes and every protected value from a string.

    A protected value longer than the text cannot occur in it, so it is skipped rather than searched for. That is what
    keeps a long prompt from costing a scan on every short line written while it is held, and it is the common case:
    a line long enough to contain the value is still searched, and still redacted, with the text around it kept.
    """
    out = text
    # Guarded against the length of the text as it arrived, not against the length of what has been replaced so far.
    # A replacement can grow the line when a form is shorter than the marker, and a candidate that the base skipped
    # because it could not fit the original line must still be skipped, or the output would differ from the base on a
    # line where an earlier replacement grew the text into a later candidate's length.
    # The active values are snapshotted before the extras are read, in the order the base evaluated its concatenation:
    # an extra iterable that ends a protection scope must not remove a value from the line being written.
    targets = _targets()
    extras = list(extra)
    for length, forms in targets:
        if length > len(text):
            continue
        for form in forms:
            if form in out:
                out = out.replace(form, REDACTED)
    for value in extras:
        # Guarded before it is derived, as at the base: an extra longer than the line cannot occur in it, and
        # deriving its forms to discover that would cost the caller a rebuild per line for nothing.
        if len(value) > len(text):
            continue
        for form in _build_forms(value):
            if form in out:
                out = out.replace(form, REDACTED)
    return redact_shapes(out)[0]


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {k: (REDACTED if SENSITIVE_KEYS.search(str(k)) else redact_value(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get(),
            "msg": redact_value(record.getMessage()),
        }
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            payload.update(redact_value(extra))
        if record.exc_info and record.exc_info[0] is not None:
            payload["exc_type"] = record.exc_info[0].__name__
            # The stack is what makes a failure diagnosable; the exception's own text inside it has been through the
            # same scrubber as every other line, so a key or a declared value is gone from it.
            payload["traceback"] = record.exc_text or formatted_traceback(record.exc_info)
        # Last layer: an object that was stringified here (default=str) never went through redact_value.
        return scrub(json.dumps(payload, default=str, separators=(",", ":")))


SERVER_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")

_factory_lock = threading.Lock()
_base_factory = logging.getLogRecordFactory()
_installed = False


def formatted_traceback(exc_info: Any) -> str:  # noqa: ANN401
    """The traceback as text with the same scrubbing every other line gets.

    The frames, their files, line numbers and the exception's type are kept: without them a 500 cannot be
    diagnosed at all. The exception's text is kept too, scrubbed, because a driver's message ("connection refused")
    is usually the whole answer; a key or a value the caller declared with ``protect`` is removed from it exactly as
    it would be from a message line. Nothing else is added: no request body, no headers, no cookie.
    """
    try:
        return scrub("".join(traceback.format_exception(*exc_info)))
    except Exception:  # noqa: BLE001 - a logging fault must never break the caller
        return f"traceback unavailable: {exc_info[0].__name__}"


def _scrubbing_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:  # noqa: ANN401
    """Build every record with its message and traceback scrubbed, whatever handler later formats it.

    A library that keeps its own handler and does not propagate never reaches the root handler, so the
    redaction has to travel with the record. The traceback is formatted here, once, and stored scrubbed on the
    record, so a handler with a plain formatter prints the scrubbed stack instead of the raw one.
    """
    record = _base_factory(*args, **kwargs)
    try:
        message = record.getMessage()
        if record.name == "uvicorn.access":
            message = re.sub(r"(/v1/github/install/callback)\?[^ ]+", r"\1", message)
        record.msg = scrub(message)
        record.args = None
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text = formatted_traceback(record.exc_info)
    except Exception:  # noqa: BLE001 - a logging fault must never break the caller
        record.msg, record.args = "log message could not be scrubbed and was dropped", None
    return record


def _safe_exception_line(kind: str, exc_type: type[BaseException], where: str = "") -> str:
    payload = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "level": "CRITICAL", "logger": kind,
               "request_id": request_id_var.get(), "msg": f"uncaught exception {where}".strip(), "exc_type": exc_type.__name__}
    return scrub(json.dumps(payload, separators=(",", ":")))


def _excepthook(exc_type: type[BaseException], _exc: BaseException, _tb: Any) -> None:  # noqa: ANN401
    sys.stderr.write(_safe_exception_line("uncaught", exc_type) + "\n")


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "unknown"
    sys.stderr.write(_safe_exception_line("uncaught.thread", args.exc_type, f"in thread {name}") + "\n")


def install_safe_excepthooks() -> None:
    """Uncaught exceptions print their type only, as one scrubbed JSON line, in the main thread and in others.

    Call this first thing in an entry point: it covers a crash that happens before ``configure_logging`` has run,
    when Python's default hook would print the full traceback with the exception text.
    """
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def configure_logging(level: str = "INFO", stream: Any = None) -> None:
    """Send every log record, ours and the server's, through ``JsonFormatter``.

    The API, the worker and the purge command call this at start-up. Without it Python's default
    handler prints the raw message and the full traceback, which carries exception text, and none of the
    redaction above would apply. The server's own loggers get their handlers removed so their records
    reach the root handler instead of a second, unredacted one. Records are scrubbed when they are
    created, so a third-party logger that keeps its own handler is covered too.
    """
    global _installed
    with _factory_lock:
        if not _installed:
            logging.setLogRecordFactory(_scrubbing_factory)
            _installed = True
    install_safe_excepthooks()
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in SERVER_LOGGERS:
        server = logging.getLogger(name)
        server.handlers[:] = []
        server.propagate = True
