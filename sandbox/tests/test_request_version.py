"""The sandbox request names its contract version (IMP-20).

The runner reads a request's shape. A request from another release that names a version this runner does not speak is
refused, rather than read as though the shape were the same. A request without the field is version 1, which is what
every caller sent before the field existed.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runner", REPO / "sandbox" / "runner" / "runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_the_current_version_is_accepted() -> None:
    assert runner.checked_request_version({"request_version": runner.REQUEST_VERSION}) == runner.REQUEST_VERSION


def test_a_request_without_the_field_is_version_one() -> None:
    assert runner.checked_request_version({}) == 1


@pytest.mark.parametrize("version", [2, 0, "1", None, True, 1.0])
def test_another_version_is_refused(version: object) -> None:
    with pytest.raises(runner.RunnerError) as caught:
        runner.checked_request_version({"request_version": version})
    assert "unsupported request version" in str(caught.value)
