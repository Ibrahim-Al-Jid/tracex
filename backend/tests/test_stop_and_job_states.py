"""A claim that came back empty is a defined refusal, not an attribute error.

Shard 4 reported ``AttributeError: 'NoneType' object has no attribute 'job_id'`` on 2026-12-05: an attempt had ended
before the job was left for reclaim, the second claim answered ``None``, and the pipeline went on to write with it.
These tests pin the answer a caller gets instead. Each one names the single change that makes it fail.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text
from tests.test_pipeline_e2e import NOW, TOOL_ROOT

from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews import pipeline


def test_a_worker_holding_no_claim_is_refused_with_a_stale_lease(engine):
    """Fails if require_current reads ``job.job_id`` before it checks the job: the caller then gets
    ``AttributeError: 'NoneType' object has no attribute 'job_id'``, which is what shard 4 reported."""
    with engine.begin() as c, pytest.raises(leases.StaleLease, match="no claimed job"):
        leases.require_current(c, None)


def test_process_job_refuses_a_job_that_was_never_claimed(engine):
    """Fails if the pipeline accepts ``None`` and discovers it later, inside a transaction, as an AttributeError."""
    with pytest.raises(leases.StaleLease, match="queue returned none"):
        pipeline.process_job(engine, None, None, load_registry(), load_limits(), TOOL_ROOT, NOW)  # type: ignore[arg-type]
    with engine.connect() as c:  # nothing was written by the refusal
        assert c.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 0


def test_the_heartbeat_and_the_finish_of_a_lost_claim_are_refused_the_same_way(engine):
    """Both write through require_current; a caller that lost its claim gets one exception type from either."""
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.heartbeat(c, None, NOW, 60)  # type: ignore[arg-type]
    with engine.begin() as c, pytest.raises(leases.StaleLease):
        leases.finish(c, None, "cancelled")  # type: ignore[arg-type]
