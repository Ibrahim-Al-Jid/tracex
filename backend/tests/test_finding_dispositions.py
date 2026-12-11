"""The owner decides what a finding is, and the decision is a record with an actor, a reason and a time.

The only lever used to be an override of the priority, and a finding could hold one state: `open`. So "we fixed it" and
"the detector stopped seeing it" read the same, and the same noise came back every review. These are the four states,
the expiry that makes an accepted risk stop applying by itself, and the regression a later run records when it observes
a finding the owner had marked fixed.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text
from tests.helpers import make_world
from tests.test_foundation_units import NOW

from tracex.modules.findings import dispositions


def _finding(engine, project_id):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                              "VALUES (:p,1,:f,'WK-001') RETURNING id"),
                         {"p": project_id, "f": f"fp-{project_id}"}).scalar_one()


def _account(engine):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return c.execute(text("SELECT id FROM accounts LIMIT 1")).scalar_one()


def test_a_decision_is_recorded_with_its_actor_reason_and_time(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    with engine.begin() as c:
        decision = dispositions.set_disposition(c, world["project_id"], finding, state="false_positive",
                                                reason="the rule matched a test fixture", actor_id=actor, now=NOW)
        row = c.execute(text("SELECT state, reason, actor_id, cause, created_at FROM finding_dispositions")).one()
        audited = c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='finding.disposition'")).scalar_one()
    assert decision.state == "false_positive"
    assert (row.state, row.reason, row.actor_id, row.cause) == ("false_positive", "the rule matched a test fixture",
                                                               actor, "owner")
    assert audited == 1


def test_the_newest_decision_is_the_one_in_force(engine) -> None:  # type: ignore[no-untyped-def]
    """Both decisions are written in one transaction, so they share created_at: the order is what makes the second one
    the one in force."""
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    with engine.begin() as c:
        dispositions.set_disposition(c, world["project_id"], finding, state="accepted_risk", reason="until the next audit",
                                     actor_id=actor, now=NOW, expires_at=NOW + timedelta(days=30))
        dispositions.set_disposition(c, world["project_id"], finding, state="fixed", reason="patched in release 4.2",
                                     actor_id=actor, now=NOW + timedelta(seconds=1))
        assert dispositions.state_of(c, world["project_id"], finding, NOW + timedelta(seconds=1)) == "fixed"


def test_an_accepted_risk_reads_as_open_once_its_expiry_passes(engine) -> None:  # type: ignore[no-untyped-def]
    """Nobody writes a row when the expiry passes: the decision stopped applying, the finding did not change."""
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    expiry = NOW + timedelta(days=7)
    with engine.begin() as c:
        dispositions.set_disposition(c, world["project_id"], finding, state="accepted_risk", reason="risk accepted",
                                     actor_id=actor, now=NOW, expires_at=expiry)
        assert dispositions.state_of(c, world["project_id"], finding, NOW + timedelta(days=1)) == "accepted_risk"
        assert dispositions.state_of(c, world["project_id"], finding, expiry) == "open"


def test_an_expiry_that_would_already_be_past_is_refused(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    with engine.begin() as c, pytest.raises(dispositions.DispositionError):
        dispositions.set_disposition(c, world["project_id"], finding, state="accepted_risk", reason="risk accepted",
                                     actor_id=actor, now=NOW, expires_at=NOW - timedelta(seconds=1))


def test_an_expiry_on_anything_but_an_accepted_risk_is_refused(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    with engine.begin() as c, pytest.raises(dispositions.DispositionError):
        dispositions.set_disposition(c, world["project_id"], finding, state="fixed", reason="patched in release 4.2",
                                     actor_id=actor, now=NOW, expires_at=NOW + timedelta(days=1))


def test_a_finding_marked_fixed_that_a_run_observes_again_is_recorded_as_regressed(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    actor = _account(engine)
    with engine.begin() as c:
        dispositions.set_disposition(c, world["project_id"], finding, state="fixed", reason="patched in release 4.2",
                                     actor_id=actor, now=NOW)
        assert dispositions.record_regression(c, world["project_id"], finding, NOW) is True
        latest = dispositions.current(c, world["project_id"], finding, NOW)
        rows = c.execute(text("SELECT cause, actor_id FROM finding_dispositions ORDER BY created_at")).all()
    assert latest is not None and latest.state == "open" and latest.cause == "regressed"
    assert [(row.cause, row.actor_id) for row in rows] == [("owner", actor), ("regressed", None)]
    # Once it is open again, a later run has nothing to record: the reopening is one fact, not one per run.
    with engine.begin() as c:
        assert dispositions.record_regression(c, world["project_id"], finding, NOW) is False


def test_a_finding_nobody_decided_about_is_open(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    finding = _finding(engine, world["project_id"])
    with engine.begin() as c:
        assert dispositions.current(c, world["project_id"], finding, NOW) is None
        assert dispositions.state_of(c, world["project_id"], finding, NOW) == "open"
        assert dispositions.record_regression(c, world["project_id"], finding, NOW) is False
