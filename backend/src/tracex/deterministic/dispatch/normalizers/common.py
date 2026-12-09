"""What the parsers share: the entry type, the path inside the sandbox, and the tool's own errors list."""

from __future__ import annotations

from typing import Any

from tracex.deterministic.dispatch.failure import NON_FATAL_TOOL_ERRORS, ToolFailure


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
