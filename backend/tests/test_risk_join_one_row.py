"""One finding row per occurrence, even when two policy versions assessed it (IMP-53, UNC-07).

`risk_assessments` is unique on `(occurrence_id, policy_version)`, so a later policy version re-assessing a stored
occurrence is legal. The list query joined it plainly, which would return that finding twice - with whichever severity
the planner reached first - and would let the keyset cursor repeat or skip a row. No writer creates a second assessment
today, so nothing was wrong yet.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from helpers import make_world
from tracex.modules.findings import service

DIGEST = "a" * 64


def _finding_with_two_assessments(engine, world):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                 "VALUES (:p,2,:fp,'WK-001') RETURNING id"),
                            {"p": world["project_id"], "fp": "f" * 64}).scalar_one()
        occurrence = c.execute(text(
            "INSERT INTO finding_occurrences(project_id,run_id,scope_id,finding_id,validation_state) "
            "VALUES (:p,:r,:s,:f,'validated') RETURNING id"),
            {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "f": finding}).scalar_one()
        for policy, severity, priority in (("risk-policy-2", "low", "P3"), ("risk-policy-3", "critical", "P0")):
            c.execute(text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,"
                           "priority,rationale) VALUES (:p,:o,:v,:s,'high',:pr,'because')"),
                      {"p": world["project_id"], "o": occurrence, "v": policy, "s": severity, "pr": priority})
    return finding


def test_two_assessments_of_one_occurrence_are_one_row_and_the_newest_wins(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding_with_two_assessments(engine, world)
    with engine.connect() as c:
        rows = service._occurrences(c, project_id=world["project_id"], run_id=world["run_id"])
        # Both assessments were written in one transaction, so they carry the same created_at and the timestamp cannot
        # decide between them: the order has to come from the sequence the rows were written in (IMP-53, UNC-07). With
        # the id as the tie-break this was a coin flip and the test failed three runs in six.
        assert c.execute(text("SELECT count(DISTINCT created_at) FROM risk_assessments")).scalar() == 1
    assert [row.finding_id for row in rows] == [finding]
    assert rows[0].severity == "critical" and rows[0].priority == "P0"


def test_the_sequence_is_monotonic_and_never_written_by_a_caller(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    _finding_with_two_assessments(engine, world)
    with engine.connect() as c:
        seqs = [row[0] for row in c.execute(text("SELECT seq FROM risk_assessments ORDER BY seq")).all()]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
        # The column is the row's own record of when it was written, so a writer cannot set it to whatever it likes.
        with pytest.raises(DBAPIError):
            c.execute(text("INSERT INTO risk_assessments(project_id,occurrence_id,policy_version,severity,confidence,"
                           "priority,rationale,seq) SELECT project_id,occurrence_id,'risk-policy-9',severity,confidence,"
                           "priority,rationale,99 FROM risk_assessments LIMIT 1"))
