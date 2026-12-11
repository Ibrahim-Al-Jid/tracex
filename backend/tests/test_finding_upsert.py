"""A finding is one row per project and fingerprint, and a later run that sees it again reuses it.

The publish stage resolves every fingerprint of the run in one statement before it writes occurrences. That statement
inserts the rows that are new and must find the ids of the ones that are already there: a finding marked fixed that a
later run observes again is the same row, not a second one.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.helpers import make_world

from tracex.modules.findings import service


def test_a_second_upsert_returns_the_row_that_is_already_there(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        first = service.upsert_findings(c, world["project_id"], {"fp-1": "WK-001"})["fp-1"]
        again = service.upsert_findings(c, world["project_id"], {"fp-1": "WK-001"})["fp-1"]
        count = c.execute(text("SELECT count(*) FROM findings")).scalar_one()
    assert again == first
    assert count == 1


def test_new_and_known_fingerprints_resolve_in_one_call(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        known = service.upsert_findings(c, world["project_id"], {"fp-1": "WK-001"})["fp-1"]
        both = service.upsert_findings(c, world["project_id"], {"fp-1": "WK-001", "fp-2": "WK-001"})
        count = c.execute(text("SELECT count(*) FROM findings")).scalar_one()
    assert both["fp-1"] == known
    assert both["fp-2"] != known
    assert count == 2
