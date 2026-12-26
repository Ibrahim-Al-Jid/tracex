"""Every declared limit is read by something (IMP-17, and E1.3 for the intake sizes).

A value in the validated schema reads as enforced. Three were not: the intake sizes ``observations_max_bytes`` and
``observations_max_records`` and the contract ceiling ``openapi_or_policy_bytes`` appeared in the ``Limits`` model and in
``configs/limits.json`` and in nothing else, because the intake that would read them was not built. They were removed
rather than left looking enforced (IMP-17). ``openapi_or_policy_bytes`` came back with the contract route (#391), and the
two intake sizes came back with the observation import (E1.3), together with ``observations_max_request_bytes``: the raw
entry cap that route's body needs at the envelope, which the configuration had never carried.

What these tests hold: the three intake values are declared in the model, carried by the configuration, and read by code
that takes them as required parameters rather than constants of its own.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from tracex.core.limits import Limits, load_limits
from tracex.modules.intake import observations

ROOT = Path(__file__).resolve().parents[2]
INTAKE = ("observations_max_bytes", "observations_max_records", "observations_max_request_bytes")


@pytest.mark.parametrize("name", INTAKE)
def test_an_intake_limit_is_in_the_model_and_the_config(name) -> None:
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))

    assert name in Limits.model_fields, "a limit the code reads is declared in the model"
    assert name in config, "and carried by the one file the model loads"


def test_the_writer_takes_both_ceilings_as_required_parameters() -> None:
    """No module default: a caller cannot fall back to a number the configuration does not carry."""
    parameters = inspect.signature(observations.measure).parameters

    for name in ("max_bytes", "max_records"):
        assert name in parameters, name
        assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY, name
        assert parameters[name].default is inspect.Parameter.empty, f"{name} must have no default"
    assert not hasattr(observations, "MAX_BYTES"), "the local constant is gone: the configuration is the only source"
    assert not hasattr(observations, "MAX_RECORDS"), "the local constant is gone: the configuration is the only source"


def test_the_three_ceilings_are_three_different_numbers() -> None:
    """The raw entry cap must not be the content ceiling under another name: that is the fault this replaced."""
    limits = load_limits()

    assert limits.observations_max_request_bytes > limits.observations_max_bytes
    assert limits.observations_max_records > 0


def test_the_config_carries_nothing_the_model_does_not_know() -> None:
    """``extra="forbid"`` is what makes that true on load, and this pins the reason the two are edited together."""
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))
    known = {field.alias or name for name, field in Limits.model_fields.items()}

    assert set(config) <= known
    assert load_limits().version == config["version"]


def test_the_note_says_nothing_is_left_unenforced() -> None:
    """The note is where a reader looks for a value that only looks enforced, so it says when there is none."""
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))
    note = config["_unenforced"]

    assert note.startswith("Nothing"), "the three intake sizes are read now, so nothing is left waiting for its code"
    for name in INTAKE:
        assert name in note, f"{name} is named where its enforcement is recorded"
