"""One adapter per engine: raw output becomes observations and a coverage row, or the run stops.

An adapter is the seam between an engine and the pipeline, and it does three things: it reads the engine's own output
through that engine's normaliser, it carries the arithmetic that proves nothing was dropped (``ToolOutput``), and it
says what the engine covered - one row per tool run, in the state vocabulary ``coverage_records`` holds, so a tool that did not
run reads ``failed`` with the reason rather than leaving an empty space that looks like a clean result.

``internal-checks`` is not an external engine, but it is under the same contract: it speaks the pipeline's shape already
and that is exactly why it was the one producer that could drop a result without anyone noticing (phase 5, step 0.2).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracex.deterministic.dispatch.normalizers import NORMALIZERS
from tracex.deterministic.dispatch.normalizers.contract import Exclusion, ToolOutput

#: The four states a coverage row may hold. They are the table's own values, not a second vocabulary.
COVERAGE_STATES = ("executed", "failed", "skipped", "not_applicable")


@dataclass(frozen=True)
class Adaptation:
    """One tool's run, adapted: the observations, what was left out, and the coverage row that records it."""

    tool_id: str
    tool_version: str
    target: str
    output: ToolOutput

    @property
    def observations(self) -> list[dict[str, Any]]:
        return self.output.observations

    @property
    def scanned(self) -> list[str]:
        return self.output.scanned

    @property
    def exclusions(self) -> list[Exclusion]:
        return self.output.exclusions

    def coverage(self) -> dict[str, Any]:
        """The row this run writes: executed, with no reason code, and the exclusions it declared beside it."""
        return {"tool_id": self.tool_id, "tool_version": self.tool_version, "target": self.target,
                "state": "executed", "reason_code": None,
                "exclusions": [{"reason": e.reason, "count": e.count, "detail": e.detail} for e in self.exclusions]}


def adapt(tool_id: str, data: Any, tool: dict[str, Any], *, target: str, tool_version: str) -> Adaptation:
    """Adapt one engine's output, or raise: a tool with no adapter, or one whose counts do not add up, does not build."""
    normalizer = NORMALIZERS.get(tool_id)
    if normalizer is None:
        raise KeyError(f"{tool_id}: no adapter, so its output has no accounting and cannot be published")
    return Adaptation(tool_id=tool_id, tool_version=tool_version, target=target, output=normalizer(data, tool))


def not_run(tool_id: str, tool_version: str, target: str, reason_code: str) -> dict[str, Any]:
    """The coverage row for a tool that did not run. A missing binary is ``failed``, never an empty result."""
    if not reason_code:
        raise ValueError("a tool that did not run has to say why")
    return {"tool_id": tool_id, "tool_version": tool_version, "target": target, "state": "failed",
            "reason_code": reason_code, "exclusions": []}


#: Every engine the pipeline can run, and the adapter that reads it. One name for the set, so a test can say which
#: engines are under the contract without listing them twice.
ADAPTERS = NORMALIZERS
