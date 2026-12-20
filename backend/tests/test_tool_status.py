"""A tool run's status is one typed vocabulary, and its wire values do not change (IMP-19, IMP-20).

The status crosses three surfaces - the runner's JSON reply, the dispatcher's classification, the static stage's record -
and was a bare string in each. It is one StrEnum now, with exactly the strings that were already on the wire, because a
status is logged and stored and a rename would change history. The request the dispatcher sends names its contract
version, and the runner speaks the same one.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tracex.deterministic.dispatch import runner as dispatch
from tracex.deterministic.dispatch.status import ToolStatus
from tracex.modules.reviews.coverage import COVERAGE_STATES

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "sandbox" / "runner" / "runner.py"


def test_the_wire_values_are_the_strings_they_always_were() -> None:
    assert {status.value for status in ToolStatus} == {
        "ok", "no_targets", "failed", "timeout", "killed", "sandbox_failed", "rejected", "missing_output",
        "output_too_large"}
    assert json.dumps({"status": ToolStatus.OK}) == '{"status": "ok"}'


def test_every_status_the_runner_emits_is_in_the_vocabulary() -> None:
    """The runner is a standalone script; its literals are read here so the two cannot drift apart."""
    text = RUNNER.read_text(encoding="utf-8")
    emitted = set(re.findall(r'status = "([a-z_]+)"', text)) | set(re.findall(r'return "([a-z_]+)"', text))
    assert emitted, "the runner's status literals are read from its source"
    assert emitted <= {status.value for status in ToolStatus}, sorted(emitted - set(ToolStatus))


def test_the_request_carries_the_version_the_runner_speaks() -> None:
    text = RUNNER.read_text(encoding="utf-8")
    assert f"REQUEST_VERSION = {dispatch.RUNNER_REQUEST_VERSION}" in text


def test_a_coverage_state_is_not_a_tool_status() -> None:
    """Two vocabularies: what a tool reported, and what the run says about a check. Folding one into the other would
    replace a tool outcome with a coverage verdict, so the coverage-only states are absent here by design."""
    coverage_only = set(COVERAGE_STATES) - {"failed"}
    assert coverage_only & {status.value for status in ToolStatus} == set()
