"""ERR-43: a log line's payload goes under `fields`, which is the only key the formatter reads.

`JsonFormatter` serialises `record.fields` and nothing else, so a call that passes `extra={"key": key}` prints its
message and drops the value the message is about. These tests hold the formatter's contract and walk the logging calls
in this lane's files, so a call site that passes its payload any other way is caught where it is written.

The walk is scoped by ``SCOPE`` below: the files role 4 owns. The same sweep over the whole tree finds one more call
site, ``modules/maintenance/service.py:225``, which belongs to role 2 and is recorded in the pull request rather than
fixed or exempted here. Widening the walk to the whole tree is a one-line change to ``SCOPE`` once that site is
corrected.
"""

from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

from tracex.infrastructure.observability.logging import JsonFormatter

SOURCE = Path(__file__).resolve().parents[1] / "src" / "tracex"
LEVELS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical"})

#: The files this walk reads: role 4's, from the audit's ownership table. ``(".",)`` is the whole tree.
SCOPE = (
    "api/app.py", "api/deps.py", "api/middleware.py",
    "api/routes/account.py", "api/routes/auth.py", "api/routes/github.py", "api/routes/scans.py",
    "security", "modules/identity", "modules/model_connections", "modules/github_intake",
    "agents", "bootstrap", "infrastructure/secrets", "infrastructure/observability", "core/errors.py",
)


def modules() -> list[Path]:
    found: dict[Path, None] = {}
    for entry in SCOPE:
        target = SOURCE / entry
        for path in ([target] if target.suffix == ".py" else sorted(target.rglob("*.py"))):
            found[path] = None
    return list(found)


def offenders() -> list[str]:
    found: list[str] = []
    for path in modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LEVELS):
                continue
            extra = next((kw for kw in node.keywords if kw.arg == "extra"), None)
            if extra is None:
                continue
            keys = [k.value for k in extra.value.keys if isinstance(k, ast.Constant)] if isinstance(
                extra.value, ast.Dict) else None
            if keys != ["fields"]:
                what = "a dict without fields" if isinstance(extra.value, ast.Dict) else "something that is not a dict"
                found.append(f"{path.relative_to(SOURCE)}:{node.lineno} passes {what} under extra")
    return found


def test_the_formatter_prints_what_is_under_fields_and_nothing_else() -> None:
    """The contract the call sites have to meet: `fields` is the payload, and a stray attribute is not printed."""
    formatter = JsonFormatter()
    record = logging.LogRecord("tracex.test", logging.WARNING, __file__, 1, "a message", None, None)
    record.fields = {"key": "raw/one"}
    record.key = "raw/two"
    payload = json.loads(formatter.format(record))
    assert payload["msg"] == "a message"
    assert payload["key"] == "raw/one"


def test_every_log_call_in_this_lane_passes_its_payload_under_fields() -> None:
    """A call that passes anything else under `extra` prints nothing it meant to print, so this lane may not have one."""
    assert offenders() == []


def test_the_walk_reads_the_files_it_says_it_does() -> None:
    """The scope is the check: a walk that read nothing, or the wrong tree, would pass for the wrong reason."""
    read = {path.relative_to(SOURCE).as_posix() for path in modules()}
    assert {"api/routes/scans.py", "infrastructure/observability/logging.py"} <= read
    assert "modules/maintenance/service.py" not in read
    assert len(read) > 50
