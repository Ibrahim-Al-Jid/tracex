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
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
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
_protected: dict[str, int] = {}


@contextmanager
def protect(*values: str | None) -> Iterator[None]:
    """Scrub these exact values from every log line written while the block runs.

    A value is counted, not just listed, so two requests that protect the same string do not unprotect it
    for each other when the first one finishes. Values too short to scrub safely are ignored.
    """
    held = [v for v in values if v and len(v) >= MIN_PROTECTED_LENGTH]
    with _protected_lock:
        for value in held:
            _protected[value] = _protected.get(value, 0) + 1
    try:
        yield
    finally:
        with _protected_lock:
            for value in held:
                if _protected[value] <= 1:
                    del _protected[value]
                else:
                    _protected[value] -= 1


def _protected_values() -> list[str]:
    with _protected_lock:
        # Longest first, so a protected value that contains another one is removed whole.
        return sorted(_protected, key=len, reverse=True)


#: A protected value longer than this is escaped on demand instead of being kept in the form cache. The cache is there
#: so a value that stays protected across many lines is escaped once; a prompt is protected for the length of one call,
#: and holding its forms here would keep the prompt text alive in a module-level cache after the call has returned.
MAX_CACHED_FORM_LENGTH = 4096


def _forms(value: str) -> tuple[str, ...]:
    """The ways a value can appear in a line: as is, JSON-escaped, as a Python repr, and the repr JSON-escaped.

    The last two are what an object holding the value looks like after ``str()`` and then serialisation. Every form is
    at least as long as the value it came from, which is what ``scrub`` relies on to skip a value that cannot fit in
    the text it is scrubbing.
    """
    if len(value) > MAX_CACHED_FORM_LENGTH:
        return _build_forms(value)
    return _cached_forms(value)


@lru_cache(maxsize=64)
def _cached_forms(value: str) -> tuple[str, ...]:
    return _build_forms(value)


def _build_forms(value: str) -> tuple[str, ...]:
    plain = value.encode("unicode_escape").decode("ascii", "backslashreplace")
    reprs = {repr(value)[1:-1], plain, plain.replace("'", "\\'"), plain.replace('"', '\\"')}
    forms = [value, json.dumps(value)[1:-1], *reprs, *(json.dumps(r)[1:-1] for r in reprs)]
    return tuple(sorted(set(forms), key=len, reverse=True))


def scrub(text: str, extra: Iterable[str] = ()) -> str:
    """Remove the known secret shapes and every protected value from a string.

    A protected value longer than the text cannot occur in it, so it is skipped rather than escaped and searched for.
    That is what keeps a long prompt from costing a scan on every short line written while it is held; a line long
    enough to contain the value is still searched, and still redacted.
    """
    out = text
    for value in [*_protected_values(), *extra]:
        if len(value) > len(text):
            continue
        for form in _forms(value):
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
