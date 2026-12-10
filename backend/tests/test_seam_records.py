"""The seam's two records hold what the seam needs, and the database refuses what it must not hold (phase 5, step 0.1).

An observation is what an engine said; a finding is what TraceX asserts. The columns added for step 0.1 are the ones
neither record could carry: the check an observation belongs to, the rule version that produced it, the identity a
dependency advisory or a secret carries, a digest of its payload, and on the finding the CWE, the declared severity and
the remediation it asserted. ``coverage_rows`` is the one new table: one row per capability per target per run.

These are the constraints, not the code that writes the rows: a state outside the four, a non-executed row with no
reason, a severity outside the policy's set, a CWE that is not a CWE, a payload digest that is not a digest and an
evidence array that is not an array are all refused by the database, so a writer with a bug fails here rather than
publishing a row nothing can read.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from tests.helpers import make_world


@pytest.fixture()
def world(engine: Engine) -> dict[str, object]:
    return make_world(engine)


def _observation(engine: Engine, w: dict[str, object], **fields: object) -> None:
    payload = {"capability_id": "CAP-WK-001-express-session", "rule_version": "1.187.0", "identity": None,
               "payload_digest": "a" * 64, **fields}
    columns = ",".join(payload)
    values = ",".join(f":{name}" for name in payload)
    with engine.begin() as c:
        # The column list is this test's own closed set and every value is a bind parameter.
        c.execute(text(f"INSERT INTO observations(project_id,run_id,scope_id,kind,rule_id,locator,normalized_payload,"  # noqa: S608
                       f"{columns}) VALUES (:p,:r,:s,'rule_match','r','{{}}'::jsonb,'{{}}'::jsonb,{values})"),
                  {"p": w["project_id"], "r": w["run_id"], "s": w["scope_id"], **payload})


def test_an_observation_records_the_check_its_rule_and_its_payload_digest(engine: Engine,
                                                                        world: dict[str, object]) -> None:
    _observation(engine, world)
    with engine.connect() as c:
        row = c.execute(text("SELECT capability_id, rule_version, payload_digest FROM observations")).one()
    assert row == ("CAP-WK-001-express-session", "1.187.0", "a" * 64)


@pytest.mark.parametrize("digest", ["not-a-digest", "A" * 64, "a" * 63])
def test_a_payload_digest_that_is_not_a_sha256_is_refused(engine: Engine, world: dict[str, object],
                                                          digest: str) -> None:
    with pytest.raises(IntegrityError):
        _observation(engine, world, payload_digest=digest)


def test_a_finding_records_the_cwe_the_severity_and_the_remediation_it_asserted(engine: Engine,
                                                                                world: dict[str, object]) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id,cwe_id,severity,"
                       "remediation) VALUES (:p,2,'f','WK-001','CWE-614','medium','Enable Secure')"),
                  {"p": world["project_id"]})
        row = c.execute(text("SELECT cwe_id, severity, remediation FROM findings")).one()
    assert row == ("CWE-614", "medium", "Enable Secure")


@pytest.mark.parametrize("column,value", [("severity", "severe"), ("cwe_id", "614"), ("cwe_id", "CWE-")])
def test_a_severity_outside_the_policy_or_a_cwe_that_is_not_one_is_refused(engine: Engine, world: dict[str, object],
                                                                           column: str, value: str) -> None:
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text(f"INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id,{column}) "  # noqa: S608 - a column name from this test's own list
                       f"VALUES (:p,2,'f','WK-001',:v)"), {"p": world["project_id"], "v": value})


def _occurrence(engine: Engine, w: dict[str, object], observations: object) -> None:
    with engine.begin() as c:
        finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                 "VALUES (:p,2,'f','WK-001') RETURNING id"), {"p": w["project_id"]}).scalar_one()
        c.execute(text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state,"
                       "observations) VALUES (:p,:f,:r,:s,'validated',CAST(:o AS jsonb))"),
                  {"p": w["project_id"], "f": finding, "r": w["run_id"], "s": w["scope_id"], "o": observations})


def test_an_occurrence_carries_the_typed_evidence_array_its_assertion_rests_on(engine: Engine,
                                                                              world: dict[str, object]) -> None:
    _occurrence(engine, world, '[{"observation_id": "o1", "tool_id": "semgrep", "rule_id": "tracex.wk-001"}]')
    with engine.connect() as c:
        row = c.execute(text("SELECT observations FROM finding_occurrences")).scalar_one()
    assert row == [{"observation_id": "o1", "tool_id": "semgrep", "rule_id": "tracex.wk-001"}]


def test_an_evidence_array_that_is_not_an_array_is_refused(engine: Engine, world: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        _occurrence(engine, world, '{"observation_id": "o1"}')


def _coverage_row(engine: Engine, w: dict[str, object], state: str, reason: str | None, target: str = "app.js",
                  capability: str = "CAP-WK-001-express-session") -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO coverage_rows(project_id,run_id,scope_id,capability_id,target,state,reason_code,"
                       "tool_id,tool_version) VALUES (:p,:r,:s,:c,:t,:st,:why,'semgrep','1.187.0')"),
                  {"p": w["project_id"], "r": w["run_id"], "s": w["scope_id"], "c": capability, "t": target,
                   "st": state, "why": reason})


def test_a_coverage_row_says_what_ran_on_what_and_why_it_did_not(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None, target="app.js")
    _coverage_row(engine, world, "failed", "tool_missing", target="server.ts")
    with engine.connect() as c:
        rows = c.execute(text("SELECT target, state, reason_code FROM coverage_rows ORDER BY target")).all()
    assert rows == [("app.js", "executed", None), ("server.ts", "failed", "tool_missing")]


@pytest.mark.parametrize("state,reason", [("partial", "tool_failed"), ("executed", "tool_failed"),
                                          ("failed", None), ("skipped", None)])
def test_a_coverage_row_outside_the_four_states_or_without_its_reason_is_refused(
        engine: Engine, world: dict[str, object], state: str, reason: str | None) -> None:
    with pytest.raises(IntegrityError):
        _coverage_row(engine, world, state, reason)


def test_one_row_per_capability_per_target_per_run(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None)
    with pytest.raises(IntegrityError):
        _coverage_row(engine, world, "failed", "tool_failed")


def test_a_coverage_row_cannot_name_another_projects_run(engine: Engine, world: dict[str, object]) -> None:
    other = make_world(engine)
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("INSERT INTO coverage_rows(project_id,run_id,scope_id,capability_id,target,state) "
                       "VALUES (:p,:r,:s,'CAP-WK-001-express-session','app.js','executed')"),
                  {"p": world["project_id"], "r": other["run_id"], "s": other["scope_id"]})


def test_a_coverage_target_is_bounded(engine: Engine, world: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        _coverage_row(engine, world, "executed", None, target="")


def test_the_scope_id_is_the_runs_own(engine: Engine, world: dict[str, object]) -> None:
    """A coverage row whose scope belongs to another run is refused: the composite key carries the run, not just ids."""
    with engine.begin() as c:
        second = c.execute(text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,2) RETURNING id"),
                           {"p": world["project_id"], "r": world["review_id"]}).scalar_one()
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("INSERT INTO coverage_rows(project_id,run_id,scope_id,capability_id,target,state) "
                       "VALUES (:p,:r,:s,'CAP-WK-001-express-session','app.js','executed')"),
                  {"p": world["project_id"], "r": second, "s": world["scope_id"]})


def test_a_capability_id_is_bounded(engine: Engine, world: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        _coverage_row(engine, world, "executed", None, capability="x" * 129)


def test_an_unknown_column_is_not_part_of_the_record(engine: Engine, world: dict[str, object]) -> None:
    """A guard against a writer that expects a column this migration did not add: the error names the column."""
    with pytest.raises(Exception, match="severity_declared|does not exist"), engine.begin() as c:
        c.execute(text("SELECT severity_declared FROM findings LIMIT 1"))


def test_a_coverage_row_is_created_with_the_row_it_belongs_to(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None)
    with engine.connect() as c:
        created = c.execute(text("SELECT created_at IS NOT NULL FROM coverage_rows")).scalar_one()
    assert created is True


def test_two_projects_may_use_the_same_capability_and_target(engine: Engine, world: dict[str, object]) -> None:
    """The uniqueness is per run, so two projects' scans of the same file are two rows, not a collision."""
    other = make_world(engine)
    _coverage_row(engine, world, "executed", None)
    with engine.begin() as c:
        c.execute(text("INSERT INTO coverage_rows(project_id,run_id,scope_id,capability_id,target,state) "
                       "VALUES (:p,:r,:s,'CAP-WK-001-express-session','app.js','executed')"),
                  {"p": other["project_id"], "r": other["run_id"], "s": other["scope_id"]})
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM coverage_rows")).scalar_one() == 2


def _rows(engine: Engine) -> Iterator[tuple[str, str]]:
    with engine.connect() as c:
        yield from c.execute(text("SELECT capability_id, target FROM coverage_rows")).all()


def test_the_ids_are_uuids(engine: Engine, world: dict[str, object]) -> None:
    _coverage_row(engine, world, "executed", None)
    with engine.connect() as c:
        row_id = c.execute(text("SELECT id FROM coverage_rows")).scalar_one()
    assert isinstance(uuid.UUID(str(row_id)), uuid.UUID)
