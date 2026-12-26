"""The public run and stage words, held to the ones the frontend declares for itself.

The contract types `state` as a string, so a value the backend starts emitting reaches the screen as an unhandled word
rather than as a type error: the two vocabularies agree today only because someone kept them in step (1-F03). This reads
the frontend's own unions out of the module that declares them and holds them to the tuples the backend projects, so a
state added on one side and not the other fails here instead of in a browser.

The order is not compared: the backend tuple is a declaration order and the frontend union is a type, and neither says
anything about how the other is read. The set is the claim - the same words, no word on one side alone.
"""

from __future__ import annotations

import re
from pathlib import Path

from tracex.modules.reviews.stages import STAGE_STATES
from tracex.modules.reviews.status import PUBLIC_RUN_STATES

REPO = Path(__file__).resolve().parents[2]
API_MODULE = REPO / "frontend" / "src" / "modules" / "assessments" / "execution" / "api.ts"


def declared(type_name: str) -> set[str]:
    """The members of one string-literal union as the frontend declares it."""
    text = API_MODULE.read_text(encoding="utf-8")
    found = re.search(rf"export type {type_name} = ([^;]+);", text)
    assert found is not None, f"{type_name} is not declared where this test reads it"
    members = re.findall(r'"([a-z_]+)"', found.group(1))
    assert members, f"{type_name} declares no string members"
    return set(members)


def test_the_run_states_are_the_same_words_on_both_sides() -> None:
    assert declared("ScanState") == set(PUBLIC_RUN_STATES)


def test_the_stage_states_are_the_same_words_on_both_sides() -> None:
    assert declared("StageState") == set(STAGE_STATES)
