"""The tool cache is on unless the deployment turns it off (ADR-038)."""

from __future__ import annotations

import pytest

from tracex.core.settings import Settings
from tracex.modules.reviews.pipeline import Attempt

SECRET = "x" * 40


def test_the_cache_is_on_when_nothing_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRACEX_TOOL_CACHE_ENABLED", raising=False)
    assert Settings(session_secret=SECRET).tool_cache_enabled is True


@pytest.mark.parametrize("value", ["false", "0"])
def test_the_variable_turns_it_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("TRACEX_TOOL_CACHE_ENABLED", value)
    assert Settings(session_secret=SECRET).tool_cache_enabled is False


def test_a_bare_attempt_still_runs_cold() -> None:
    """The library default is unchanged: only the worker, which passes the setting, caches."""
    assert Attempt.__dataclass_fields__["tool_cache"].default is False
