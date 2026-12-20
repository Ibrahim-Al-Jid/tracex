"""A committed static unit carries the contract it was written under, and a resume refuses one that cannot say
whether checks were omitted (ERR-14).

The omission decision lives in the payload: `unreported`, `penalised` and `incomplete_reporting`. A payload written
before those keys existed has none of them, so `payload.get(..., [])` reads as "nothing was omitted" and the unit would
publish executed coverage rows with no verdict behind them. The marker in the payload is what tells the two apart, and
the resume fails closed rather than replaying the unit - a replay would add a second set of tool_runs and observations
to the same run, because commit only inserts.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from tests.conftest import run_attempt
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.engine import checkpoints, recovery
from tracex.engine.run import _publish, process_job
from tracex.infrastructure.jobs import leases

NOW = datetime(2026, 1, 1, tzinfo=UTC)
LATER = NOW + timedelta(seconds=3600)
NEEDS_TOOLS = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                 reason=tool_reason("semgrep", bubblewrap=True))


class Crash(BaseException):
    """The worker died after the static unit committed and before anything was published."""


def _crash_first_publish(monkeypatch) -> None:
    real = _publish
    state = {"crashed": False}

    def crashing(*args, **kwargs):
        if not state["crashed"]:
            state["crashed"] = True
            raise Crash()
        return real(*args, **kwargs)

    monkeypatch.setattr("tracex.engine.run._publish", crashing)


def _reclaim(eng, worker="w2"):
    with eng.begin() as c:
        job = leases.claim_next(c, worker, LATER, 60)
    if job is None:  # the crashed attempt's job is the only one that can be reclaimed here
        raise AssertionError("nothing was queued to reclaim")
    return job


def _counts(eng, run_id, project_id) -> dict[str, int]:
    """The rows this run owns, so a database shared with another run cannot make two counts agree by accident."""
    with eng.connect() as c:
        return {
            "tool_runs": c.execute(text("SELECT count(*) FROM tool_runs WHERE run_id=:r"), {"r": run_id}).scalar_one(),
            "observations": c.execute(text("SELECT count(*) FROM observations WHERE run_id=:r"), {"r": run_id}).scalar_one(),
            "reports": c.execute(text("SELECT count(*) FROM reports WHERE project_id=:p"), {"p": project_id}).scalar_one(),
            "coverage_records": c.execute(text("SELECT count(*) FROM coverage_records WHERE run_id=:r"),
                                          {"r": run_id}).scalar_one(),
            "run_checkpoints": c.execute(text("SELECT count(*) FROM run_checkpoints WHERE run_id=:r"),
                                         {"r": run_id}).scalar_one(),
        }


@NEEDS_TOOLS
def test_a_payload_without_the_omission_decision_fails_the_resume_and_publishes_nothing(fresh_db_url, tmp_path,
                                                                                       monkeypatch) -> None:
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng, job, store))
    before = _counts(eng, w["run_id"], w["project_id"])
    assert before["reports"] == 0 and before["coverage_records"] == 0
    # The payload as a build before this change wrote it: same rows, no marker, none of the three keys, and no
    # per-tool read sets either. The table is append-only by trigger, so the old payload is a newer generation rather
    # than an edit of the committed one. The marker is the older guard, so a payload old enough to lack the read sets
    # is refused here rather than reaching publish with no answer about what any tool read.
    with eng.begin() as c:
        payload = c.execute(text("SELECT payload FROM run_checkpoints")).scalar_one()
        generation = c.execute(text("SELECT max(generation) FROM run_checkpoints")).scalar_one()
        state_ref = recovery.digest_of(checkpoints.digest_rows(c, job))
        for key in ("omission_decision", "unreported", "penalised", "incomplete_reporting", "tool_scanned"):
            payload.pop(key, None)
        c.execute(text("INSERT INTO run_checkpoints(project_id, run_id, stage_id, generation, state_ref, payload) "
                       "VALUES (:pr, :r, 'static_analysis', :g, :s, CAST(:p AS jsonb))"),
                  {"pr": job.project_id, "r": job.run_id, "g": generation + 1, "s": state_ref, "p": json.dumps(payload)})

    job2 = _reclaim(eng)
    assert process_job(run_attempt(eng, job2, store)) == "failed:internal_error"
    after = _counts(eng, w["run_id"], w["project_id"])
    # Nothing was published from the payload, and nothing was replayed into it either.
    assert after["reports"] == 0, "a run that could not read the decision published a report"
    assert after["coverage_records"] == 0, "executed rows were published from a payload that cannot support them"
    assert after["tool_runs"] == before["tool_runs"] and after["observations"] == before["observations"], (
        "the failed resume re-ran the tools instead of refusing the payload")
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM review_runs")).scalar_one() == "failed"
        # The run is failed and nothing is left open. The static stage's own row still reads completed from the
        # attempt that committed the unit: the resume fails before the stage writes a new attempt row, which is a
        # fact about this failure's observability rather than something to assert as a stage-level "failed".
        assert not c.execute(text("SELECT state FROM stage_runs WHERE state IN ('running','queued')")).scalars().all()


@NEEDS_TOOLS
def test_a_current_payload_resumes_and_publishes_what_a_fresh_run_publishes(fresh_db_url, tmp_path, monkeypatch) -> None:
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(run_attempt(eng, job, store)) == "completed"
    fresh = _counts(eng, w["run_id"], w["project_id"])

    eng2, w2, store2, job2 = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng2, job2, store2))
    committed = _counts(eng2, w2["run_id"], w2["project_id"])
    monkeypatch.undo()
    job2b = _reclaim(eng2, worker="w3")
    assert process_job(run_attempt(eng2, job2b, store2)) == "completed"
    resumed = _counts(eng2, w2["run_id"], w2["project_id"])

    # The committed unit is reloaded, not replayed: the tool rows the first attempt wrote are the rows the run has.
    assert resumed["tool_runs"] == committed["tool_runs"] and resumed["observations"] == committed["observations"]
    assert resumed["tool_runs"] == fresh["tool_runs"] and resumed["observations"] == fresh["observations"]
    assert resumed["reports"] == 1 and resumed["coverage_records"] == fresh["coverage_records"]


@NEEDS_TOOLS
def test_a_marked_payload_without_the_per_tool_map_resumes_to_unreported_reads_not_the_tree(
        fresh_db_url, tmp_path, monkeypatch) -> None:
    """The marker is there and the per-tool read sets are not: the resume says unreported, it does not measure the tree.

    This is the payload shape the marker cannot rule out by age - a unit committed by a build that wrote the omission
    decision and the three lists but not the map. Nothing is re-run, no row claims a file was read, no gap is measured
    from a map that was never carried, and the run is not partial for it.
    """
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _crash_first_publish(monkeypatch)
    with pytest.raises(Crash):
        process_job(run_attempt(eng, job, store))
    before = _counts(eng, w["run_id"], w["project_id"])
    assert before["reports"] == 0 and before["coverage_records"] == 0
    with eng.begin() as c:
        payload = c.execute(text("SELECT payload FROM run_checkpoints")).scalar_one()
        generation = c.execute(text("SELECT max(generation) FROM run_checkpoints")).scalar_one()
        state_ref = recovery.digest_of(checkpoints.digest_rows(c, job))
        assert payload["omission_decision"] == checkpoints.OMISSION_DECISION, "this payload keeps the marker"
        payload.pop("tool_scanned")
        c.execute(text("INSERT INTO run_checkpoints(project_id, run_id, stage_id, generation, state_ref, payload) "
                       "VALUES (:pr, :r, 'static_analysis', :g, :s, CAST(:p AS jsonb))"),
                  {"pr": job.project_id, "r": job.run_id, "g": generation + 1, "s": state_ref,
                   "p": json.dumps(payload)})

    job2 = _reclaim(eng)
    assert process_job(run_attempt(eng, job2, store)) == "completed", (
        "the checks ran; the map is what is missing, so the run is not partial for it")
    after = _counts(eng, w["run_id"], w["project_id"])
    assert after["reports"] == 1, "the resumed unit published nothing"
    assert after["tool_runs"] == before["tool_runs"] and after["observations"] == before["observations"], (
        "the failed resume re-ran the tools instead of reloading the committed unit")
    with eng.connect() as c:
        rows = c.execute(text(
            "SELECT check_id, target, state, reason, eligible_count, reviewed_count FROM coverage_records "
            "WHERE run_id=:r AND check_id NOT LIKE 'agent:%' AND check_id NOT LIKE 'unclaimed:%' "
            "AND check_id NOT LIKE 'framework:%'"), {"r": w["run_id"]}).all()
    assert len(rows) == len({(row.check_id, row.target) for row in rows}), (
        f"the resumed run published a duplicate coverage row: {len(rows)} rows for "
        f"{len({(row.check_id, row.target) for row in rows})} check/target pairs")
    assert {row.target for row in rows} == {"."}, (
        "a per-target row was published, and a row per target is only written when one went unread: "
        f"{sorted({row.target for row in rows} - {'.'})}")
    unreported = [row for row in rows if "does not report which files it read" in (row.reason or "")]
    assert unreported, "no check was published as having an unreported read set"
    assert all(row.state == "executed" and row.reviewed_count == 0 for row in unreported), (
        "an unreported record claims a count, or is not an executed record")
    assert all(row.eligible_count > 0 for row in unreported), "the eligible count is measured and stays measured"
    assert not [row for row in rows if "did not report reading every eligible file" in (row.reason or "")], (
        "a gap was measured from a map the payload never carried")
    assert not [row for row in rows if row.reason == "the analyser read none of the eligible files"], (
        "a check was measured against the run's single scanned set instead of being reported as unreported")
    assert not [row for row in rows if row.state == "executed" and row.reviewed_count], (
        "a row claims files were read from a payload that says nothing about what any tool read")
