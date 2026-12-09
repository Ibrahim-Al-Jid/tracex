"""What the sandbox is told to enforce, against what the runner actually reads.

The runner takes its limits out of the request it is handed and falls back to its own default for anything absent, so a
limit the backend configures and never sends is a limit nothing enforces. This pins the keys that are sent, parses the
runner for the keys it reads, and names the difference instead of leaving it in a configuration file nobody reads
against the runner.
"""

from __future__ import annotations

import re
from pathlib import Path

from tracex.core.limits import load_limits
from tracex.intelligence.tools.execution import runner_limits

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "analyzer-runtime" / "runner" / "runner.py"

#: The limits the backend hands the sandbox today. Changing this set changes what a scan is allowed to do, so it is
#: pinned: a run that sends more has to say so here.
SENT = frozenset({"max_processes", "memory_bytes", "wall_seconds"})

#: Limits the runner reads and the backend configures but does not send. The runner falls back to its own default, so
#: the configured value is not what enforces anything. Recorded as a gap in the BE-03 report, not fixed silently.
NOT_SENT = frozenset({"max_output_bytes", "scratch_bytes"})

#: Limits the runner reads that no backend setting names: they are the runtime profile's own values, so the profile is
#: the only place they are decided. Pinned here so a profile change that starts reading another key is noticed.
RUNNER_ONLY = frozenset({"cpu_seconds", "max_file_bytes", "max_open_files"})


def _runner_keys() -> set[str]:
    text = RUNNER.read_text(encoding="utf-8")
    return set(re.findall(r'limits\.get\("([a-z_]+)"', text)) | set(re.findall(r'"([a-z_]+)" in limits', text))


def test_the_sent_limits_are_the_configured_ones() -> None:
    limits = load_limits()
    assert runner_limits(limits) == {
        "wall_seconds": limits.analyzer_timeout_seconds,
        "memory_bytes": limits.analyzer_memory_bytes,
        "max_processes": limits.analyzer_max_processes,
    }


def test_every_key_the_runner_reads_is_sent_or_named_as_a_gap() -> None:
    assert _runner_keys() == SENT | NOT_SENT | RUNNER_ONLY, f"the runner reads {sorted(_runner_keys())}"
    assert set(runner_limits(load_limits())) == SENT


def test_the_unsent_limits_are_configured_and_so_are_expected_to_bind() -> None:
    """Both are positive values in ``configs/limits.json``; nothing hands either to the sandbox today."""
    limits = load_limits()
    assert limits.analyzer_scratch_bytes > 0
    assert limits.analyzer_max_output_bytes > 0
