"""Reading one finding reads one occurrence, not the finding's whole history (IMP-28).

A finding that a hundred runs have seen has a hundred occurrences. The single-finding route read all of them, with their
evidence, and returned the first - so the read grew with the asset's history while the docstring said it did not.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from helpers import make_world
from tracex.modules.findings import service


def test_one_finding_reads_one_occurrence(engine, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_second_run=True)
    with engine.begin() as c:
        finding = c.execute(text(
            "INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
            "VALUES (:p,2,:fp,'WK-001') RETURNING id"),
            {"p": world["project_id"], "fp": "f" * 64}).scalar_one()
        for run_id in (world["run_id"], world["run2_id"]):
            c.execute(text("INSERT INTO finding_occurrences(project_id,run_id,scope_id,finding_id,validation_state) "
                           "SELECT :p,:r,:s,:f,'validated' FROM run_scopes WHERE run_id=:r AND project_id=:p"),
                      {"p": world["project_id"], "r": run_id, "f": finding, "s": world["scope_id"]})
    seen: list[Any] = []
    real = service._occurrences

    def counted(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(kwargs.get("fetch"))
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "_occurrences", counted)
    one = service.find(engine.connect(), project_id=world["project_id"], run_id=world["run_id"], finding_id=finding)
    assert one.finding_id == finding
    assert seen == [1]  # one row asked for, not the whole history



