"""The seam's two records hold what the seam needs, and the database refuses what it must not hold (detection catalogue, 0.1, 0.3).

An observation is what an engine said; a finding is what TraceX asserts. Step 0.1 adds two columns to the observation -
the check it belongs to and the fingerprint of the rule that produced it - and adds nothing to the finding, whose CWE,
declared severity and remediation are the weakness record's, read through ``weakness_id``. Step 0.3 adds a ``target`` to
``coverage_records`` so one check pointed at several files is several rows, each saying what it read.

These are the constraints, not the code that writes the rows: a coverage row with no reason when it did not execute, a
target that is empty, and a row naming another project's run are refused by the database, so a writer with a bug fails
here rather than publishing a row nothing can read.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from tests.helpers import make_world


@pytest.fixture()
def world(engine: Engine) -> dict[str, object]:
    return make_world(engine)


def _observation(engine: Engine, w: dict[str, object], capability_id: str | None = "CAP-WK-001-express-session",
                 rule_fingerprint: str | None = "a" * 64) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO observations(project_id,run_id,scope_id,kind,rule_id,locator,normalized_payload,"
                       "capability_id,rule_fingerprint) "
                       "VALUES (:p,:r,:s,'rule_match','r','{}'::jsonb,'{}'::jsonb,:cap,:fp)"),
                  {"p": w["project_id"], "r": w["run_id"], "s": w["scope_id"],
                   "cap": capability_id, "fp": rule_fingerprint})


def test_an_observation_records_the_check_and_the_rule_fingerprint(engine: Engine,
                                                                  world: dict[str, object]) -> None:
    _observation(engine, world)
    with engine.connect() as c:
        row = c.execute(text("SELECT capability_id, rule_fingerprint FROM observations")).one()
    assert row == ("CAP-WK-001-express-session", "a" * 64)


def test_an_observation_written_before_the_columns_existed_is_still_a_row(engine: Engine,
                                                                         world: dict[str, object]) -> None:
    """Null is a real state: the check of an old row is the one the registry resolves for its rule today."""
    _observation(engine, world, capability_id=None, rule_fingerprint=None)
    with engine.connect() as c:
        assert c.execute(text("SELECT capability_id, rule_fingerprint FROM observations")).one() == (None, None)


COLUMN_READS = {"cwe_id": text("SELECT cwe_id FROM findings LIMIT 1"),
                "severity": text("SELECT severity FROM findings LIMIT 1"),
                "remediation": text("SELECT remediation FROM findings LIMIT 1")}


@pytest.mark.parametrize("column", sorted(COLUMN_READS))
def test_the_finding_does_not_copy_what_the_weakness_record_says(engine: Engine, world: dict[str, object],
                                                                column: str) -> None:
    """A second copy of the catalogue's answer could disagree with it; the finding keeps only ``weakness_id``."""
    with pytest.raises(Exception, match=f'column "{column}" does not exist'), engine.begin() as c:
        c.execute(COLUMN_READS[column])


def test_an_occurrence_does_not_carry_its_own_evidence_array(engine: Engine, world: dict[str, object]) -> None:
    with pytest.raises(Exception, match='column "observations" does not exist'), engine.begin() as c:
        c.execute(text("SELECT observations FROM finding_occurrences LIMIT 1"))


WITH_TARGET = text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason,target) "
                   "VALUES (:p,:r,:s,:k,:st,:re,:t)")
WITHOUT_TARGET = text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state,reason) "
                      "VALUES (:p,:r,:s,:k,:st,:re)")


def _coverage_row(engine: Engine, w: dict[str, object], state: str, reason: str | None, target: str | None = "app.js",
                  check: str = "CAP-WK-001-express-session") -> None:
    values: dict[str, object] = {"p": w["project_id"], "r": w["run_id"], "s": w["scope_id"], "k": check, "st": state,
                                 "re": reason}
    with engine.begin() as c:
        if target is None:  # the column's own default is the subject of one test, so it must not be written here
            c.execute(WITHOUT_TARGET, values)
        else:
            c.execute(WITH_TARGET, {**values, "t": target})


def test_a_coverage_record_says_what_ran_on_what(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None, target="requirements.lock")
    _coverage_row(engine, world, "skipped", "osv-scanner did not read poetry.lock", target="poetry.lock")
    with engine.connect() as c:
        rows = c.execute(text("SELECT target, state, reason FROM coverage_records ORDER BY target")).all()
    assert rows == [("poetry.lock", "skipped", "osv-scanner did not read poetry.lock"),
                    ("requirements.lock", "executed", None)]


def test_the_target_defaults_to_the_snapshot(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None, target=None)
    with engine.connect() as c:
        assert c.execute(text("SELECT target FROM coverage_records")).scalar_one() == "."


def test_one_check_per_target_is_one_row(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None, target="requirements.lock")
    with pytest.raises(IntegrityError, match="uq_coverage_records_run_id_scope_id_check_id_target"):
        _coverage_row(engine, world, "executed", None, target="requirements.lock")


@pytest.mark.parametrize("state,reason", [("passed", None), ("failed", None), ("skipped", None)])
def test_a_coverage_state_outside_the_six_or_without_its_reason_is_refused(
        engine: Engine, world: dict[str, object], state: str, reason: str | None) -> None:
    with pytest.raises(IntegrityError):
        _coverage_row(engine, world, state, reason)


def test_a_coverage_target_is_bounded(engine: Engine, world: dict[str, object]) -> None:
    with pytest.raises(IntegrityError, match="ck_coverage_records_target_len"):
        _coverage_row(engine, world, "executed", None, target="")
    with pytest.raises(IntegrityError, match="ck_coverage_records_target_len"):
        _coverage_row(engine, world, "executed", None, target="a" * 513)


def test_a_coverage_record_cannot_name_another_projects_run(engine: Engine, world: dict[str, object]) -> None:
    other = make_world(engine)
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,state) "
                       "VALUES (:p,:r,:s,'CAP-WK-001-express-session','executed')"),
                  {"p": world["project_id"], "r": other["run_id"], "s": world["scope_id"]})


def test_the_ids_are_uuids(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None)
    with engine.connect() as c:
        row_id = c.execute(text("SELECT id FROM coverage_records")).scalar_one()
    assert isinstance(uuid.UUID(str(row_id)), uuid.UUID)
