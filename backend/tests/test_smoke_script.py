"""scripts/smoke.sh prints the number of checks it ran, and the number is the checks it made.

The operations chapter used to state a count the script did not agree with, in two different ways at once. The fix was
to stop stating it in prose and have the script say it, so this test pins the half that can drift silently: the count in
the last line has to be the number of checks the run actually made. A dead port makes every check fail, which exercises
the failure line and its count without a running stack.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_last_line_counts_the_checks_the_run_made() -> None:
    run = subprocess.run(
        ["bash", str(ROOT / "scripts" / "smoke.sh"), "http://127.0.0.1:9"],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert run.returncode == 1, run.stdout + run.stderr
    results = [line for line in run.stdout.splitlines() if line.startswith(("ok ", "FAIL "))]
    match = re.search(r"SMOKE FAILED: \S+ \((\d+) of (\d+) checks failed\)", run.stdout)
    assert match, run.stdout
    failed, ran = (int(group) for group in match.groups())
    assert ran == len(results)
    assert failed == sum(1 for line in results if line.startswith("FAIL "))
