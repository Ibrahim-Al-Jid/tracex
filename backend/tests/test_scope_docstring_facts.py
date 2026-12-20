"""ERR-33: the scope module's docstring says what its own code does.

The module that decides what source may leave the host told a reader that the code-sharing setting did not exist and
that a missing language vocabulary fell back on a built-in set. Both were contradicted a few lines below: the setting is
stored on the account and read before every task, and a missing vocabulary stops the service. These assertions hold the
prose to the code, because a docstring that overstates a privacy control is a decision waiting to be made by accident.
"""

from __future__ import annotations

import pytest

from tracex.agents.models import scope
from tracex.agents.models.scope import ModelLanguagesUnavailable, load_model_languages


def test_a_missing_language_vocabulary_stops_the_service(tmp_path):  # noqa: ANN001
    """The behaviour the docstring used to contradict."""
    with pytest.raises(ModelLanguagesUnavailable):
        load_model_languages(tmp_path)


def test_the_docstring_names_the_account_setting_that_stores_the_choice() -> None:
    prose = scope.__doc__ or ""
    assert "No account setting stores it yet" not in prose
    assert "share_code_with_models" in prose and "share_code_for_run" in prose


def test_the_docstring_says_a_missing_vocabulary_stops_the_service() -> None:
    prose = scope.__doc__ or ""
    assert "ModelLanguagesUnavailable" in prose
    assert "without that file, or with it before the flag lands, keeps the built-in set" not in prose
