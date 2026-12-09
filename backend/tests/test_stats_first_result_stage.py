"""The stage that ends "time to first usable result" is named by the caller, not spelled inside the SQL."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from tracex.infrastructure.observability import stats
from tracex.modules.reviews.stages import REPORT


class _Result:
    """One query's answer: a single all-zero row for ``.one()``, and no rows when iterated."""

    def one(self) -> Any:
        return SimpleNamespace(queued=0, leased=0, oldest_queued=None, n=0, p50=None, p95=None)

    def __iter__(self) -> Any:
        return iter(())


class _Recorder:
    """A connection that keeps every statement and its parameters and answers with no data."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        self.calls.append((str(statement), dict(params or {})))
        return _Result()


def _first_result_query(stage: str) -> tuple[str, dict[str, Any]]:
    conn = _Recorder()
    stats.collect(conn, datetime(2026, 1, 1, tzinfo=UTC), first_result_stage=stage)  # type: ignore[arg-type]
    (call,) = [c for c in conn.calls if "review_runs" in c[0]]
    return call


def test_the_stage_reaches_the_first_result_query_as_a_parameter() -> None:
    """Two different stages, two different parameters, and the same query text: the value is what flows, not a literal."""
    sql_a, params_a = _first_result_query("stage_a")
    sql_b, params_b = _first_result_query("stage_b")
    assert params_a["stage"] == "stage_a" and params_b["stage"] == "stage_b"
    assert sql_a == sql_b
    assert "s.stage_id = :stage" in sql_a
    assert "'report'" not in sql_a and "stage_a" not in sql_a


def test_the_worker_passes_the_report_stage() -> None:
    import inspect

    from tracex.worker import stats as worker_stats

    assert "first_result_stage=REPORT" in inspect.getsource(worker_stats)
    assert REPORT == "report"
