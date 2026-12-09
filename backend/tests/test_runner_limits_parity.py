"""What the sandbox is told to enforce, against what the runner actually reads.

The runner takes its limits out of the request it is handed and falls back to its own default for anything absent, so a
limit the backend configures and never sends is a limit nothing enforces. This pins the keys that are sent, parses the
runner for the keys it reads, and pins the refusal a run gets when its output passes the bound.
"""

from __future__ import annotations

import re
from pathlib import Path

from tracex.core.limits import load_limits
from tracex.intelligence.tools.execution import runner_limits
from tracex.intelligence.tools.failure import ToolFailure, classify_failure
from tracex.modules.reviews import status

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "analyzer-runtime" / "runner" / "runner.py"

#: The limits the backend hands the sandbox. Changing this set changes what a scan is allowed to do, so it is pinned:
#: a run that sends more, or stops sending one of these, has to say so here.
SENT = frozenset({"max_output_bytes", "max_processes", "memory_bytes", "scratch_bytes", "wall_seconds"})

#: Limits the runner reads that no backend setting names: they are the runtime profile's own values, so the profile is
#: the only place they are decided. Pinned so a profile change that starts reading another key is noticed.
RUNNER_ONLY = frozenset({"cpu_seconds", "max_file_bytes", "max_open_files"})

MIB = 1024 * 1024


def _runner_keys() -> set[str]:
    text = RUNNER.read_text(encoding="utf-8")
    return set(re.findall(r'limits\.get\("([a-z_]+)"', text)) | set(re.findall(r'"([a-z_]+)" in limits', text))


def test_the_sent_limits_are_the_configured_ones() -> None:
    limits = load_limits()
    assert runner_limits(limits) == {
        "wall_seconds": limits.analyzer_timeout_seconds,
        "memory_bytes": limits.analyzer_memory_bytes,
        "max_processes": limits.analyzer_max_processes,
        "scratch_bytes": limits.analyzer_scratch_bytes,
        "max_output_bytes": limits.analyzer_max_output_bytes,
    }


def test_every_key_the_runner_reads_is_sent_or_is_the_profiles_own() -> None:
    assert _runner_keys() == SENT | RUNNER_ONLY, f"the runner reads {sorted(_runner_keys())}"
    assert set(runner_limits(load_limits())) == SENT


def test_the_output_bounds_are_the_ones_the_public_message_names() -> None:
    """The refusal quotes both numbers, so a changed bound has to change the sentence a customer reads."""
    limits = load_limits()
    assert limits.analyzer_max_output_bytes == 10 * MIB
    assert limits.analyzer_scratch_bytes == 256 * MIB
    message = status.reason_message("output_too_large")
    assert status.reason_code("output_too_large") == "tool_output_limit"
    assert "10 MiB" in message and "256 MiB" in message


def test_an_output_over_the_bound_is_a_refusal_that_names_the_tool() -> None:
    """The runner's own word for both bounds reaches the pipeline as a failure, not as an empty result."""
    failed = classify_failure({"status": "output_too_large", "exit_code": 0, "output_bytes": 11 * MIB,
                               "tool_id": "trivy", "stderr_tail": ""}, "trivy")
    assert isinstance(failed, ToolFailure)
    assert failed.status == "output_too_large"
    assert failed.tool == "trivy"
