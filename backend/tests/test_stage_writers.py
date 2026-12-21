"""Every write to ``stage_runs`` comes from ``backend/src/tracex/modules/reviews/stages.py``, and the words it writes are that module's.

Stage state is written by two processes: the API queues the stages when a scan is created and cancels them, and the
worker moves them and closes them. If one of those writers keeps its own copy of the vocabulary, changing what a stage
state means in ``stages`` leaves that writer behind, and the run says two different things about the same stage. The
first test below is the guard against a new writer; the second drives the one path that used to bypass the module.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.test_worker_attempts import T0, _queued, env  # noqa: F401  the API world and a queued job

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.jobs import leases
from tracex.worker.main import run_once

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
STAGES_MODULE = "modules/reviews/stages.py"
WRITE = re.compile(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+stage_runs\b", re.IGNORECASE)


def test_only_the_stages_module_writes_stage_rows() -> None:
    """Any file under ``src/tracex`` that names a write against ``stage_runs`` fails this, unless it is the stages module.

    This is not a list of files kept by hand: a new writer is an offender the moment it appears, without anyone
    updating the test. What it cannot see is a statement built at runtime from a table name, and there is exactly one
    of those: the project purge, which deletes a project's rows wholesale from a list of tables (``modules/projects/
    purge.py``). That delete is named here and in the PR rather than routed through the stage module, because purging
    a project is not a stage transition.
    """
    offenders: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        if relative == STAGES_MODULE:
            continue
        found = [line.strip() for line in path.read_text().splitlines() if WRITE.search(line)]
        if found:
            offenders[relative] = found
    assert offenders == {}, f"stage_runs is written outside {STAGES_MODULE}: {offenders}"


def test_a_job_at_its_attempt_cap_closes_its_stages_through_the_module(env) -> None:  # noqa: F811
    """The lease path used to write stage rows itself, with the state and reason spelled inline.

    A job that has used every attempt it is allowed now says so and nothing else; the worker closes the job, the run
    and the open stages in the claim's transaction, and the stages are closed by ``stages.fail_open``. The stage that
    already finished is left as it is.
    """
    eng, store, _login = env
    _, job = _queued(env)
    with eng.begin() as c:
        c.execute(text("UPDATE jobs SET attempt=:a WHERE id=:id"), {"a": leases.MAX_ATTEMPTS, "id": job.job_id})
        c.execute(
            text("UPDATE stage_runs SET state='completed', started_at=:n, ended_at=:n "
                 "WHERE project_id=:p AND run_id=:r AND stage_id='ingest'"),
            {"n": T0, "p": job.project_id, "r": job.run_id})

    later = T0 + timedelta(seconds=5)
    settings = Settings(session_secret=SecretStr("y" * 40), analyzer_tool_root=TOOL_ROOT)
    assert run_once(eng, settings, load_limits(), store, "w2", lambda: later) is None

    with eng.connect() as c:
        rows = {r.stage_id: r for r in c.execute(
            text("SELECT stage_id,state,reason,ended_at FROM stage_runs WHERE run_id=:r"), {"r": job.run_id})}
        job_state = c.execute(text("SELECT state FROM jobs WHERE id=:id"), {"id": job.job_id}).scalar_one()
        run_state = c.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": job.run_id}).scalar_one()
    assert job_state == "failed" and run_state == "failed"
    assert rows["ingest"].state == "completed" and rows["ingest"].reason is None
    for stage_id in ("static_analysis", "report"):
        assert rows[stage_id].state == "failed"
        assert rows[stage_id].reason == "internal_error"  # the vocabulary stages.py writes, not a copy of it
        assert rows[stage_id].ended_at is not None
