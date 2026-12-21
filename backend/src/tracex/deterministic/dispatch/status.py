"""The statuses a tool run carries, in one place, with the wire values unchanged (IMP-19).

A tool run's status crosses three surfaces: the sandbox runner writes it into its JSON reply, the dispatcher classifies
it into a failure or a result, and the static stage records it. It was a bare string in all three, so a typo was a
silently unknown status and a reader had to grep for the set. This names them. The values are exactly the strings that
were already on the wire, because a stored or logged status is not something a rename may change.
"""

from __future__ import annotations

from enum import StrEnum


class ToolStatus(StrEnum):
    """Every status a runner reply or a tool result may carry, spelled as it is on the wire."""

    OK = "ok"
    NO_TARGETS = "no_targets"          # the dispatcher's own: nothing eligible, so the tool never started
    FAILED = "failed"
    TIMEOUT = "timeout"
    KILLED = "killed"
    SANDBOX_FAILED = "sandbox_failed"
    REJECTED = "rejected"              # the runner refused the request before any tool started
    MISSING_OUTPUT = "missing_output"
    OUTPUT_TOO_LARGE = "output_too_large"
