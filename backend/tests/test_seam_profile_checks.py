"""The profile's own refusals, and the refusal a run gets when no agent side is installed.

Both used to sit where nobody looked. The six checks on a profile were in ``agents/profiles.py`` and no test drove any of
them: a profile that names an unknown stopping reason, or a reviewer that claims it may propose, was refused at start-up
by code no test had ever executed. The refusal for a missing agent side arrived with the seam and had the same hole.

Each test here builds a profile from a real one and breaks exactly one thing, so the message it asserts is the message
that thing produces and not a neighbouring check's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tracex import seam
from tracex.agents.profiles import PROFILES_DIR

#: A specialist that may propose candidates, a specialist that may not, and a reviewer: the three shapes the checks below
#: tell apart. They are read from the profiles the engine ships, so a change to one of those files is felt here.
SPECIALIST = "source_config"
NON_PROPOSING = "dependency"
REVIEWER = "policy_reviewer"


def _document(key: str) -> dict[str, Any]:
    return json.loads((Path(PROFILES_DIR) / key / "profile.json").read_text(encoding="utf-8"))


def _refused(key: str, **sections: dict[str, Any]) -> str:
    """The message a profile built from ``key`` with ``sections`` replaced is refused with."""
    document = _document(key)
    document.update(sections)
    with pytest.raises(ValidationError) as refused:
        seam.AgentProfile.model_validate(document)
    return str(refused.value)


def test_a_read_function_named_twice_is_refused() -> None:
    document = _document(SPECIALIST)
    twice = (*document["allowed_reads"], document["allowed_reads"][0])
    assert f"{document['id']}: duplicate read function" in _refused(SPECIALIST, allowed_reads=list(twice))


def test_an_unknown_stopping_reason_is_refused() -> None:
    document = _document(SPECIALIST)
    assert f"{document['id']}: unknown stopping reason" in _refused(SPECIALIST, stopping=["completion", "gave_up"])


def test_an_unknown_output_schema_is_refused() -> None:
    document = _document(SPECIALIST)
    assert f"{document['id']}: unknown output schema" in _refused(SPECIALIST, output_schema="specialist-output-9")


def test_a_reviewer_that_may_propose_is_refused() -> None:
    document = _document(REVIEWER)
    limits = {**document["limits"], "may_propose_candidates": True, "max_candidates": 1}
    assert f"{document['id']}: a reviewer proposes nothing and owns no tool output" in _refused(REVIEWER, limits=limits)


def test_a_reviewer_that_owns_a_tool_is_refused() -> None:
    document = _document(REVIEWER)
    assert f"{document['id']}: a reviewer proposes nothing and owns no tool output" in _refused(
        REVIEWER, owns_tools=["semgrep"]
    )


def test_candidates_reserved_on_a_profile_that_may_not_propose_are_refused() -> None:
    document = _document(NON_PROPOSING)
    limits = {**document["limits"], "max_candidates": 3}
    assert f"{document['id']}: max_candidates set on a profile that may not propose candidates" in _refused(
        NON_PROPOSING, limits=limits
    )


def test_a_profile_without_structured_output_is_refused() -> None:
    document = _document(SPECIALIST)
    model = {**document["model"], "structured_output": False}
    assert f"{document['id']}: every profile needs structured output" in _refused(SPECIALIST, model=model)


def test_a_run_with_no_agent_side_installed_is_refused_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The refusal says what is missing, not ``AttributeError`` on ``None``. The installed side is put back afterwards."""
    monkeypatch.setattr(seam, "_default_side", None)
    with pytest.raises(RuntimeError) as refused:
        seam.agent_side()
    message = str(refused.value)
    assert "no agent side is installed" in message
    assert "tracex.bootstrap.agent_side" in message
    assert "side=" in message
