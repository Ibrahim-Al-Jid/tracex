"""A review records what each static-analysis tool cost, and the stats report reads it back (F2)."""
from __future__ import annotations

import shutil
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from tests.test_pipeline_e2e import TOOL_ROOT, _setup
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits
from tracex.infrastructure.observability import stats
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import Attempt, process_job
from tracex.modules.reviews.stages import REPORT

NOW = datetime(2026, 1, 1, tzinfo=UTC)
pytestmark = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                reason=tool_reason("semgrep", bubblewrap=True))


def test_each_tool_run_leaves_one_resource_usage_row_and_stats_reports_it(fresh_db_url, tmp_path):
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    with eng.connect() as c:
        rows = c.execute(text("SELECT task_id, tool_calls, elapsed_ms, bytes FROM resource_usage ORDER BY task_id")).all()
        # one row per tool that ran: gitleaks reads every file, semgrep reads the JavaScript (PR 3)
        assert [(r.task_id, r.tool_calls) for r in rows] == [("gitleaks", 1), ("semgrep", 1)]
        assert all(r.elapsed_ms > 0 for r in rows)
        runs = c.execute(text("SELECT count(*) FROM tool_runs")).scalar_one()
        assert runs == 2
    with create_engine(fresh_db_url).connect() as c:
        report = stats.collect(c, datetime.now(UTC), first_result_stage=REPORT)
    assert [(a["task"], a["count"]) for a in report["analyzers"]] == [("gitleaks", 1), ("semgrep", 1)]
