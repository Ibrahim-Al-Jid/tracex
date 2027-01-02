"""What a detach has to delete, and what it refuses to name.

``enqueue`` runs inside the owner's transaction, so its two decisions are made here rather than at deletion time: an
inline export has no object behind it and is not queued, and a reference it cannot read as "this project's object at
one version" is refused instead of being queued for a delete that would either miss or reach another project's bytes.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from helpers import make_world
from tracex.infrastructure.storage.deletions import enqueue


def _queued(c) -> int:
    return int(c.execute(text("SELECT count(*) FROM pending_object_deletions")).scalar_one())


def test_an_inline_export_has_no_object_to_delete(engine) -> None:
    w = make_world(engine)
    with engine.begin() as c:
        enqueue(c, w["project_id"], f"projects/{w['project_id']}/report.json", "export")
        assert _queued(c) == 0


@pytest.mark.parametrize("ref", [
    "projects/00000000-0000-0000-0000-000000000000/report@1",  # another project's object
    "projects/{pid}/report",  # no version: which bytes would be deleted is unstated
])
def test_a_reference_it_cannot_read_is_refused(engine, ref: str) -> None:
    w = make_world(engine)
    with engine.begin() as c:
        with pytest.raises(ValueError):
            enqueue(c, w["project_id"], ref.format(pid=w["project_id"]), "cache")
        assert _queued(c) == 0


def test_one_object_queued_twice_is_one_deletion(engine) -> None:
    w = make_world(engine)
    ref = f"projects/{w['project_id']}/objects/abc@2"
    with engine.begin() as c:
        enqueue(c, w["project_id"], ref, "cache")
        enqueue(c, w["project_id"], ref, "cache")
        assert _queued(c) == 1
