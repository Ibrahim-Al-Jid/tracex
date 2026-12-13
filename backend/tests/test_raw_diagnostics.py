"""What a tool said is kept, served, and dropped when its window closes.

A finding is a summary. When someone disputes one, the answer is the tool's own output, which the run keeps for the
retention window its limits declare and then lets go, because it is the largest thing a review leaves behind.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from helpers import make_world
from tracex.api.routes import diagnostics
from tracex.core.errors import NotFound, Unavailable
from tracex.core.limits import load_limits
from tracex.deterministic.dispatch.runner import record_of
from tracex.engine import checkpoints
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStoreError, ObjectUnavailable
from tracex.modules.maintenance.service import expire_raw_diagnostics
from tracex.modules.reviews import stages as stage_rows

TOOL_TEXT = '{"results": [{"check_id": "tracex.wk-001.x", "path": "settings.py"}]}'


def test_the_record_is_scrubbed_and_cut_at_the_byte_limit() -> None:
    assert record_of("key AKIAIOSFODNN7EXAMPLE", 100) == "key [REDACTED]"
    assert record_of("x" * 40, 10) == "x" * 10 + "\n[truncated at 10 bytes]"


def _tool_run(engine, world, *, tool_id: str = "semgrep"):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        stage = c.execute(
            text("SELECT id FROM stage_runs WHERE project_id=:p AND run_id=:r AND stage_id=:g"),
            {"p": world["project_id"], "r": world["run_id"], "g": stage_rows.STATIC_ANALYSIS}).scalar()
        if stage is None:
            stage_rows.queue(c, world["project_id"], world["run_id"])
            stage = stage_rows.stage_run_id(c, world["project_id"], world["run_id"], stage_rows.STATIC_ANALYSIS)
        return c.execute(
            text("INSERT INTO tool_runs(project_id,run_id,stage_run_id,tool_id,tool_version,config_digest,state) "
                 "VALUES (:p,:r,:s,:t,'1','d','completed') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": stage, "t": tool_id}).scalar_one()


def test_committing_a_tool_run_keeps_its_output_and_points_the_row_at_it(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    run_id = _tool_run(engine, world)
    store = LocalObjectStore(tmp_path / "obj")
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=run_id, tool_id="semgrep", raw_output=TOOL_TEXT)
        ref = c.execute(text("SELECT raw_output_ref FROM tool_runs WHERE id=:i"), {"i": run_id}).scalar_one()
    key, _, version = ref.partition("@")
    assert store.get(key, version).decode() == TOOL_TEXT


def test_the_route_serves_the_kept_output_and_404s_without_one(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    kept = _tool_run(engine, world)
    quiet = _tool_run(engine, world, tool_id="trivy")
    store = LocalObjectStore(tmp_path / "obj")
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=kept, tool_id="semgrep", raw_output=TOOL_TEXT)
        rows = diagnostics.tool_runs(c, project_id=world["project_id"], run_id=world["run_id"])
        assert {row["tool_id"]: row["raw_available"] for row in rows} == {"semgrep": True, "trivy": False}
        assert diagnostics.raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                      tool_run_id=str(kept)) == TOOL_TEXT.encode()
        with pytest.raises(NotFound):
            diagnostics.raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                   tool_run_id=str(quiet))


def test_the_window_closes_and_the_output_goes(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    run_id = _tool_run(engine, world)
    store = LocalObjectStore(tmp_path / "obj")
    limits = load_limits()
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=run_id, tool_id="semgrep", raw_output=TOOL_TEXT)
        ref = c.execute(text("SELECT raw_output_ref FROM tool_runs WHERE id=:i"), {"i": run_id}).scalar_one()
    later = datetime.now(UTC) + timedelta(seconds=limits.raw_diagnostic_ttl_seconds + 60)
    assert expire_raw_diagnostics(engine, store, limits, later) == 1
    with engine.begin() as c:
        assert c.execute(text("SELECT raw_output_ref FROM tool_runs WHERE id=:i"), {"i": run_id}).scalar() is None
    key, _, version = ref.partition("@")
    with pytest.raises(ObjectStoreError):
        store.get(key, version)


def test_a_store_that_cannot_answer_is_a_503_not_a_404(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """TX-033: the row names the output and the store could not read it.

    The two answers mean opposite things to the person reading: 404 says the output was purged and they should stop
    looking, 503 says it is still there and the store was busy. Only the second is true here.
    """
    world = make_world(engine, with_artifact_version=True)
    kept = _tool_run(engine, world)
    store = LocalObjectStore(tmp_path / "obj")
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=kept, tool_id="semgrep", raw_output=TOOL_TEXT)

    class Busy:
        def get(self, _key: str, _version: str) -> bytes:
            raise ObjectUnavailable("object store call failed: SlowDown")

    with engine.begin() as c, pytest.raises(Unavailable) as raised:
        diagnostics.raw_output(c, Busy(), project_id=world["project_id"], run_id=world["run_id"],  # type: ignore[arg-type]
                               tool_run_id=str(kept))
    assert raised.value.retryable is True
