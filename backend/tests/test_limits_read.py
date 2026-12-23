"""Every declared limit is read by something (IMP-17).

A value in the validated schema reads as enforced. Three were not: the intake sizes ``openapi_or_policy_bytes``,
``observations_max_bytes`` and ``observations_max_records`` appeared in the ``Limits`` model and in
``configs/limits.json`` and in nothing else, because the intake that would read them is not built. The decision taken
here is to remove them rather than leave them looking enforced, and to record the gap where the intake is described
(docs/gaps.md, ADR-016) instead of in the schema.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import Limits, load_limits

ROOT = Path(__file__).resolve().parents[2]
REMOVED = ("observations_max_bytes", "observations_max_records")


@pytest.mark.parametrize("name", REMOVED)
def test_a_removed_limit_is_not_in_the_model_or_the_config(name) -> None:
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))

    assert name not in Limits.model_fields
    assert name not in config


def test_the_config_carries_nothing_the_model_does_not_know() -> None:
    """``extra="forbid"`` is what makes that true on load, and this pins the reason the two are edited together."""
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))
    known = {field.alias or name for name, field in Limits.model_fields.items()}

    assert set(config) <= known
    assert load_limits().version == config["version"]


def test_the_note_names_what_is_still_unenforced() -> None:
    config = json.loads((ROOT / "configs" / "limits.json").read_text(encoding="utf-8"))
    note = config["_unenforced"]

    for name in REMOVED:
        assert name in note, "the removal is recorded where a reader looks for the unenforced values"
    # The note used to say "nothing" was unenforced. It cannot while two keys are still waiting for their
    # code, so it names them instead - and it names what is read, so a reader can tell the two apart.
    assert "openapi_or_policy_bytes" in note
