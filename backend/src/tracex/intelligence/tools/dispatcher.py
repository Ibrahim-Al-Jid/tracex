"""Worker-side tool dispatch. The worker names a registered tool; the isolated runner does the rest.

No arbitrary commands, no uploaded configs: a run is handed the rule directory the pipeline assembles from the check
folders the plan covers, one folder per check, and reads nothing else.

The work is in three places and this module is the name callers use: `execution` starts the runner and watches the
process, `failure` describes what went wrong in loggable numbers, and `normalizers` parses each tool's own answer.
"""

from __future__ import annotations

from tracex.intelligence.tools.execution import (
    ToolResult,
    resolve_config,
    run_registered_tool,
)
from tracex.intelligence.tools.failure import (
    STDERR_CLASSES,
    ToolCancelled,
    ToolFailure,
    classify_failure,
    core_exit,
    core_exit_shape,
    core_exit_word,
    failure_facts,
    failure_words,
    stderr_class,
)
from tracex.intelligence.tools.normalizers import (
    NORMALIZERS,
    _tool_error_notes,
)

__all__ = [
    "ToolResult",
    "resolve_config",
    "run_registered_tool",
    "STDERR_CLASSES",
    "ToolCancelled",
    "ToolFailure",
    "classify_failure",
    "core_exit",
    "core_exit_shape",
    "core_exit_word",
    "failure_facts",
    "failure_words",
    "stderr_class",
    "NORMALIZERS",
    "_tool_error_notes",
]
