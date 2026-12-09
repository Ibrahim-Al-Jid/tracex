"""R1.5 review fixes H1 and H2: a crash after or inside the D5 stages resumes without re-dispatching or double-spending.

The worker's death is a BaseException out of a model call, so the pipeline's own failure handling never runs
(the same simulation tests/test_d6_recovery.py uses).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.test_d5_specialists import _interp, _proposing
from tests.test_d6_recovery import NEEDS_TOOLS, Crash, _reclaim
from tests.test_foundation_units import NOW
from tests.test_pipeline_e2e import TOOL_ROOT, _setup

from tracex.core.limits import load_limits
from tracex.intelligence.agents.runtime import RunModel
from tracex.intelligence.models.contracts import GenerationResponse
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.analysis import SpecialistSeam
from tracex.modules.reviews.pipeline import Attempt, process_job

#: A WK-014 fixture: its capability is still `implemented`, so the rule candidate stays `needs_review` and the
#: reviewer has two units to resume through, which is what this file is about.
HTTPONLY = Path(__file__).parent / "fixtures" / "pipeline" / "httponly"


def _seam(script, calls: Counter, crash_on=None):
    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            agent = request.metadata["agent"]
            if crash_on == agent and calls["crashed"] == 0:
                calls["crashed"] += 1
                raise Crash()
            calls[agent] += 1
            return GenerationResponse(provider="fake", model="m", content=script(agent, request.messages[-1].content),
                                      status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
        return gen
    return SpecialistSeam(make, RunModel("fake", "m"), share_code=True)


def _rows(eng, run_id=None):
    with eng.connect() as c:
        return c.execute(text("SELECT agent_id, unit_id, attempt, state FROM agent_runs ORDER BY agent_id, unit_id, attempt")).all()


def _run(eng, job, store, seam):
    return process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                           specialists=seam,
                       ))


@NEEDS_TOOLS
def test_h1_a_crash_after_the_specialist_stage_does_not_re_dispatch_a_specialist(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY)
    calls: Counter = Counter()
    seam = _seam(_proposing("uncertain", weakness="WK-014"), calls, crash_on="AGT-003")
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    assert calls["AGT-001"] == 1 and calls["AGT-003"] == 0
    assert any(r.agent_id == "AGT-003" and r.state == "running" for r in _rows(eng)), "the dead reviewer row is open"
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    assert calls["AGT-001"] == 1, "the specialist was reloaded from its checkpoint, not run again"
    # the rule finding and the specialist's own candidate both need review: one call each, both made by the resumed attempt
    # (the call that died with the first worker is counted under 'crashed')
    assert calls["AGT-003"] == 2


@NEEDS_TOOLS
def test_h2_a_crash_then_complete_leaves_no_running_row_and_one_closed_attempt_per_dead_unit(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY)
    calls: Counter = Counter()
    seam = _seam(_proposing("uncertain", weakness="WK-014"), calls, crash_on="AGT-003")
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    rows = _rows(eng)
    assert not [r for r in rows if r.state == "running"], rows
    reviewer = [r for r in rows if r.agent_id == "AGT-003"]
    assert [r.attempt for r in reviewer] == [1, 2] and reviewer[0].state == "failed" and reviewer[1].state == "completed"
    assert len({(r.unit_id, r.attempt) for r in rows}) == len(rows), "(unit, attempt) is unique"


@NEEDS_TOOLS
def test_h1_the_resumed_run_spends_no_more_calls_than_the_limit_across_both_attempts(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY)
    calls: Counter = Counter()
    seam = _seam(_interp, calls, crash_on="AGT-003")
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    # one specialist call, the reviewer's call that died with the first worker, and the reviewer's call of the second attempt
    assert dict(calls) == {"AGT-001": 1, "crashed": 1, "AGT-003": 1}
    assert sum(calls.values()) == 3 <= load_limits().model_calls_per_review
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
        assert c.execute(text("SELECT count(*) FROM reports")).scalar_one() == 1
    assert rep["findings"]

