"""The limits a request hands the runner are limits, or the request is refused (IMP-04).

The runner took the request's limits with ``v <= limits[k]`` and no type check. A string raised a TypeError out of the
runner as a traceback rather than a refusal; a negative number was accepted as a bound; a bool passed as 1. None of
those is a limit the sandbox can enforce, and a refusal says so before anything is started.

That the timeout path kills the process group and removes the container is exercised by the isolation suite
(``test_isolation.py::test_wall_clock_timeout_kills_process_tree``), which needs bubblewrap and is not run here.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runner", REPO / "sandbox" / "runner" / "runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

PROFILE = {"wall_seconds": 120, "cpu_seconds": 120, "memory_bytes": 8589934592, "max_processes": 256,
           "max_open_files": 512, "max_file_bytes": 67108864}


def test_a_tighter_limit_is_taken() -> None:
    assert runner.checked_limits({"wall_seconds": 30}, PROFILE) == {"wall_seconds": 30}


def test_a_looser_limit_is_clamped_to_the_profile() -> None:
    assert runner.checked_limits({"wall_seconds": 100000}, PROFILE) == {"wall_seconds": 120}


@pytest.mark.parametrize("value", ["60", 60.5, None, True, -1, 0])
def test_a_value_that_is_not_a_positive_whole_number_is_refused(value: object) -> None:
    with pytest.raises(runner.RunnerError) as caught:
        runner.checked_limits({"wall_seconds": value}, PROFILE)
    assert "positive whole number" in str(caught.value)


def test_a_key_the_profile_does_not_carry_is_refused() -> None:
    with pytest.raises(runner.RunnerError) as caught:
        runner.checked_limits({"gpu_seconds": 10}, PROFILE)
    assert "not a limit this profile carries" in str(caught.value)


def test_limits_that_are_not_an_object_are_refused() -> None:
    with pytest.raises(runner.RunnerError):
        runner.checked_limits(["wall_seconds"], PROFILE)


def test_a_refused_limit_comes_back_as_a_refusal_not_a_traceback(tmp_path: Path) -> None:
    """Through ``run``: the reply the dispatcher reads is a rejected status, and nothing was started."""
    request = {"profile": "static-offline", "tool_id": "gitleaks", "source_dir": str(tmp_path),
               "output_dir": str(tmp_path), "limits": {"wall_seconds": "sixty"}}
    with pytest.raises(runner.RunnerError) as caught:
        runner.run(request)
    assert "positive whole number" in str(caught.value)
