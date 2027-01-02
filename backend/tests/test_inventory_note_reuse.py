"""A resumed attempt reports the inventory count its first attempt measured (IMP-32).

The static stage's dependency note - "N resolved packages from M lockfile(s)" - is built by reading and parsing every
lockfile in the snapshot. On a resumed attempt the tools do not run again, and the note was measured again anyway, over
the same tree, to say the same sentence. The count is now stored with the committed unit and reused; a unit committed
before the note was carried has no key and is measured as it always was, which is why the absence of the key and a run
with no lockfiles are kept apart.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tracex.engine.stages import static


def test_a_malformed_name_does_not_hide_a_second_lockfile(tmp_path) -> None:
    paths = ["package-lock.json", "web/package-lock.json"]
    (tmp_path / "web").mkdir()
    (tmp_path / paths[0]).write_text('{"lockfileVersion":3,"packages":{"node_modules/a":{"name":["a"],"version":"1"}}}')
    (tmp_path / paths[1]).write_text('{"dependencies":{"b":{"version":"1"}}}')
    snapshot = SimpleNamespace(root=tmp_path, files=[SimpleNamespace(path=p) for p in paths])
    assert static._inventory_note(snapshot) == (
        "dependency inventory: 1 resolved packages from 1 lockfile(s); 1 lockfile(s) could not be parsed"
    )


def test_a_recorded_note_is_reused_without_reading_anything(monkeypatch) -> None:
    def fail(_snap):  # noqa: ANN001, ANN202 - the point is that it is never called
        raise AssertionError("the lockfiles were read again on a resumed attempt")

    monkeypatch.setattr(static, "_inventory_note", fail)
    checkpoint = SimpleNamespace(payload={"inventory_note": "dependency inventory: 4 resolved packages from 1 lockfile(s)"})
    assert static._note_for_resume(checkpoint, None) == "dependency inventory: 4 resolved packages from 1 lockfile(s)"


def test_a_unit_without_the_key_is_measured(monkeypatch) -> None:
    monkeypatch.setattr(static, "_inventory_note", lambda _snap: "measured here")
    assert static._note_for_resume(SimpleNamespace(payload={"scanned": []}), None) == "measured here"


def test_a_run_with_no_lockfiles_records_that_it_had_none(monkeypatch) -> None:
    """The recorded value may be None, and that is a measured answer, not a missing one."""
    def fail(_snap):  # noqa: ANN001, ANN202
        raise AssertionError("a recorded empty inventory was measured again")

    monkeypatch.setattr(static, "_inventory_note", fail)
    assert static._note_for_resume(SimpleNamespace(payload={"inventory_note": None}), None) is None


@pytest.mark.parametrize("payload", [{}, {"inventory_note": "x"}, {"inventory_note": None}])
def test_the_checkpoint_reader_tells_absent_from_empty(payload: dict) -> None:
    from tracex.engine import checkpoints

    known, stored = checkpoints.stored_inventory_note(SimpleNamespace(payload=payload))
    assert known is ("inventory_note" in payload)
    assert stored == payload.get("inventory_note")
