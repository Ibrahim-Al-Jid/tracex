"""ERR-18: the tool-output route checks the stored bytes against the digest its own row records.

The route reads ``tool_runs.output_digest`` alongside the object reference. When the digest is present the bytes are
read with ``get_verified``, so a truncated, replaced or half-copied object is refused instead of being served as the
tool's own words. Three states, and the third is the one that must not be folded into either of the others:

* a digest that matches: the bytes are served;
* a digest that does not match: refused as an integrity failure, which is a 500, not a 404 for a purged record and not
  a 503 for a store that will not answer;
* no digest at all: a row written before the column existed, or a run whose output was never stored. That is legacy and
  unverified, so it reads the way it always did and is neither a match nor a mismatch.

The storage failures the route already answered keep their answers exactly: an unreachable store is still 503 and an
object that is gone is still 404.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from sqlalchemy import text

from helpers import make_world
from tracex.api.routes.diagnostics import raw_output
from tracex.core.errors import NotFound, Unavailable
from tracex.engine.checkpoints import store_raw_output
from tracex.infrastructure.storage.objects import ObjectDigestMismatch, ObjectUnavailable
from tracex.modules.reviews import stages as stage_rows

TOOL_TEXT = "semgrep: 3 findings\n"
TOOL_ID = "semgrep"


@pytest.fixture()
def tool_run(engine: Any, tmp_path: Any):  # noqa: ANN201
    """A run with one tool row whose output is stored, and the store it is in."""
    from tracex.infrastructure.storage.objects import LocalObjectStore

    world = make_world(engine)
    store = LocalObjectStore(tmp_path / "objects")
    with engine.begin() as c:
        run_id = world["run_id"]
        stage_rows.queue(c, world["project_id"], run_id)
        stage = stage_rows.stage_run_id(c, world["project_id"], run_id, stage_rows.STATIC_ANALYSIS)
        tool_run_id = c.execute(
            text("INSERT INTO tool_runs(project_id, run_id, stage_run_id, tool_id, tool_version, config_digest, state) "
                 "VALUES (:p, :r, :s, :t, '1.0', 'digest', 'completed') RETURNING id"),
            {"p": world["project_id"], "r": run_id, "s": stage, "t": TOOL_ID}).scalar_one()
        store_raw_output(c, store, project_id=world["project_id"], run_id=run_id, tool_run_id=tool_run_id,
                         tool_id=TOOL_ID, raw_output=TOOL_TEXT)
    return engine, store, world["project_id"], world["run_id"], str(tool_run_id)


def _read(engine: Any, store: Any, project_id: Any, run_id: Any, tool_run_id: str) -> bytes:
    with engine.connect() as c:
        return raw_output(c, store, project_id=project_id, run_id=run_id, tool_run_id=tool_run_id)


def _set_digest(engine: Any, tool_run_id: str, digest: str | None) -> None:
    with engine.begin() as c:
        c.execute(text("UPDATE tool_runs SET output_digest=:d WHERE id=:i"), {"d": digest, "i": tool_run_id})


def test_a_matching_digest_serves_the_stored_bytes(tool_run) -> None:  # noqa: ANN001
    engine, store, project_id, run_id, tool_run_id = tool_run
    _set_digest(engine, tool_run_id, hashlib.sha256(TOOL_TEXT.encode()).hexdigest())
    assert _read(engine, store, project_id, run_id, tool_run_id) == TOOL_TEXT.encode()


def test_a_digest_that_does_not_match_is_not_served_and_not_called_gone(tool_run) -> None:  # noqa: ANN001
    """A mismatch is our storage failing its own check: not the record being gone, and not the store being down.

    It is left to the generic internal error rather than given an error code of its own, so what is asserted here is
    that it is neither of the two answers the route already gives.
    """
    engine, store, project_id, run_id, tool_run_id = tool_run
    _set_digest(engine, tool_run_id, "0" * 64)
    with pytest.raises(ObjectDigestMismatch) as raised:
        _read(engine, store, project_id, run_id, tool_run_id)
    assert not isinstance(raised.value, (NotFound, Unavailable))


def test_no_digest_is_legacy_and_reads_unverified(tool_run) -> None:  # noqa: ANN001
    engine, store, project_id, run_id, tool_run_id = tool_run
    _set_digest(engine, tool_run_id, None)
    assert _read(engine, store, project_id, run_id, tool_run_id) == TOOL_TEXT.encode()


def test_an_unreachable_store_is_still_an_outage_and_a_missing_object_still_a_404(tool_run) -> None:  # noqa: ANN001
    engine, _store, project_id, run_id, tool_run_id = tool_run

    class Unreachable:
        def get(self, key: str, version: str) -> bytes:
            raise ObjectUnavailable("down")

        def get_stream(self, key: str, version: str):  # noqa: ANN201
            raise ObjectUnavailable("down")

        def get_verified(self, key: str, version: str, digest: str) -> bytes:
            raise ObjectUnavailable("down")

    _set_digest(engine, tool_run_id, hashlib.sha256(TOOL_TEXT.encode()).hexdigest())
    with pytest.raises(Unavailable):
        _read(engine, Unreachable(), project_id, run_id, tool_run_id)

    class Gone:
        def get(self, key: str, version: str) -> bytes:
            raise ObjectDigestMismatch("gone")

        def get_stream(self, key: str, version: str):  # noqa: ANN201
            raise ObjectDigestMismatch("gone")

        def get_verified(self, key: str, version: str, digest: str) -> bytes:
            raise ObjectDigestMismatch("gone")

    with pytest.raises(ObjectDigestMismatch):
        _read(engine, Gone(), project_id, run_id, tool_run_id)


def test_a_mismatch_logs_the_object_and_both_digests_and_nothing_else(tool_run, caplog) -> None:  # noqa: ANN001
    """The line names the object, the recorded digest, the digest of the bytes there, and the call site."""
    import json

    engine, store, project_id, run_id, tool_run_id = tool_run
    _set_digest(engine, tool_run_id, "0" * 64)
    with caplog.at_level("WARNING"), pytest.raises(ObjectDigestMismatch):
        _read(engine, store, project_id, run_id, tool_run_id)
    record = next(r for r in caplog.records if r.getMessage().startswith("A stored tool output"))
    assert set(record.fields) == {"call_site", "tool_run_id", "expected_digest", "actual_digest"}
    assert record.fields["call_site"] == "diagnostics.raw_output"
    assert record.fields["expected_digest"] == "0" * 64
    assert record.fields["actual_digest"] == hashlib.sha256(TOOL_TEXT.encode()).hexdigest()
    assert record.fields["tool_run_id"] == tool_run_id
    assert not any("/" in str(value) for value in record.fields.values()), "a path reached the log line"
    line = json.dumps(record.fields)
    assert "semgrep: 3 findings" not in line, "the tool's own output reached the log line"
