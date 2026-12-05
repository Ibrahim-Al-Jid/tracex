"""The environment setting defaults to production, accepts only known names and treats empty as unset."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tracex.core.settings import Settings

SECRET = "x" * 40


def test_default_is_production_when_nothing_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRACEX_ENVIRONMENT", raising=False)
    assert Settings(session_secret=SECRET).environment == "production"


def test_empty_value_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRACEX_ENVIRONMENT", "")
    assert Settings(session_secret=SECRET).environment == "production"


@pytest.mark.parametrize("name", ["development", "test", "staging", "production"])
def test_known_names_are_accepted(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("TRACEX_ENVIRONMENT", name)
    assert Settings(session_secret=SECRET).environment == name


@pytest.mark.parametrize("name", ["prod", "Development", "dev", "testing"])
def test_unknown_names_are_refused(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("TRACEX_ENVIRONMENT", name)
    with pytest.raises(ValidationError):
        Settings(session_secret=SECRET)
