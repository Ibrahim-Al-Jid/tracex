"""run_model_unit files a unit under the stage its caller names (no database)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from tracex.engine import units
from tracex.modules.reviews import stages as stage_rows


class _Reached(Exception):
    """Raised at the INSERT into agent_runs, once its statement and parameters have been recorded."""


class _Conn:
    def __init__(self) -> None:
        self.insert: tuple[str, dict[str, Any]] | None = None
        self.stage_lookup: tuple[str, dict[str, Any]] | None = None

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        sql = str(statement)
        if "INSERT INTO agent_runs" in sql:
            self.insert = (sql, dict(params or {}))
            return SimpleNamespace(scalar_one=self._stop)
        if "FROM stage_runs" in sql and "stage_id=:s" in sql:
            self.stage_lookup = (sql, dict(params or {}))
        return SimpleNamespace(scalar_one=lambda: 0)

    @staticmethod
    def _stop() -> Any:
        raise _Reached


def _insert_for(monkeypatch: pytest.MonkeyPatch, stage: str) -> tuple[tuple[str, dict[str, Any]], tuple[str, dict[str, Any]]]:
    conn = _Conn()

    @contextmanager
    def begin() -> Any:
        yield conn

    monkeypatch.setattr(units.leases, "require_current", lambda *_: None)
    monkeypatch.setattr(units.recovery, "require_not_cancelled", lambda *_: None)
    monkeypatch.setattr(units, "load_committed", lambda *_: None)
    job = SimpleNamespace(project_id="p", run_id="r")
    unit = SimpleNamespace(key="u1", profile="v1")
    budget = SimpleNamespace(call_limit=2, token_limit=100)
    with pytest.raises(_Reached):
        units.run_model_unit(SimpleNamespace(begin=begin), job, None, unit, budget,  # type: ignore[arg-type]
                             datetime(2026, 1, 1, tzinfo=UTC), stage_id=stage)
    assert conn.insert is not None and conn.stage_lookup is not None
    return conn.stage_lookup, conn.insert


def test_the_stage_the_caller_names_reaches_the_insert(monkeypatch: pytest.MonkeyPatch) -> None:
    """The unit names a stage id; the shared rule resolves it to the run's stage row and inserts that.

    The name reaches the lookup, which is the statement that can carry it: the row records the ``stage_runs`` id. Both
    calls insert the same statement, so the stage is data and never part of the SQL.
    """
    (lookup_a, lookup_params_a), (sql_a, params_a) = _insert_for(monkeypatch, "stage_a")
    (lookup_b, lookup_params_b), (sql_b, params_b) = _insert_for(monkeypatch, "stage_b")
    assert lookup_params_a["s"] == "stage_a" and lookup_params_b["s"] == "stage_b"
    assert lookup_a == lookup_b and "stage_id=:s" in lookup_a
    assert sql_a == sql_b and "stage_a" not in sql_a
    assert params_a["s"] == 0 and params_b["s"] == 0  # the resolved stage_runs id, not the name


def test_the_stage_is_required() -> None:
    with pytest.raises(TypeError):
        units.run_model_unit(None, None, None, None, None, None)  # type: ignore[call-arg,arg-type]


def test_the_pipeline_passes_the_static_analysis_stage() -> None:
    import inspect

    from tracex.engine.run import _run_model_units

    assert "stage_id=stage_rows.STATIC_ANALYSIS" in inspect.getsource(_run_model_units)
    assert stage_rows.STATIC_ANALYSIS == "static_analysis"
