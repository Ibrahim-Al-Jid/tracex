"""A missing finding answers 404 and a rejected decision answers 422, and a type decides which (ERR-11, IMP-09).

The two routes used to distinguish them by searching the exception's message for the words "not found". A reworded
message in either raiser would have turned a 404 into a 422, or hidden a real "not found" as a validation failure, and
the client branches on the status.
"""

from __future__ import annotations

import uuid

import pytest

from helpers import make_world
from test_api_flow import env as flow_env  # noqa: F401  (the fixture is used by name)
from test_api_flow import setup_project, zip_bytes
from tracex.modules.findings.dispositions import DispositionError, DispositionNotFound, set_disposition
from tracex.modules.risk.overrides import OverrideError, OverrideNotFound, set_override


def test_a_missing_finding_is_its_own_type_and_still_the_domain_error(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    missing = uuid.uuid4()
    with engine.begin() as c, pytest.raises(OverrideNotFound):
        set_override(c, world["project_id"], missing, "P1", "a reason long enough", world["account_id"])
    with engine.begin() as c, pytest.raises(DispositionNotFound):
        set_disposition(c, world["project_id"], missing, state="fixed", reason="a reason long enough",
                        actor_id=world["account_id"], now=_now())
    # Every existing caller catches the base type, so the new type adds a distinction and removes none.
    assert issubclass(OverrideNotFound, OverrideError)
    assert issubclass(DispositionNotFound, DispositionError)


def test_a_rejected_decision_is_not_a_not_found(engine) -> None:  # type: ignore[no-untyped-def]
    """The other half: a bad priority or state is still the base type, and must not answer 404."""
    world = make_world(engine)
    with engine.begin() as c, pytest.raises(OverrideError) as refused:
        set_override(c, world["project_id"], uuid.uuid4(), "P9", "a reason long enough", world["account_id"])
    assert not isinstance(refused.value, OverrideNotFound)


def _now():  # type: ignore[no-untyped-def]
    from datetime import UTC, datetime

    return datetime(2026, 1, 1, tzinfo=UTC)


def test_the_override_route_answers_404_and_422_for_the_two_cases(flow_env) -> None:  # noqa: F811
    _eng, _store, login = flow_env
    cl, h = login("a")
    pid, _aid, _iid, _fin = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    missing = uuid.uuid4()
    gone = cl.put(f"/v1/projects/{pid}/findings/{missing}/override", json={"priority": "P1", "reason": "because it is"},
                  headers={**h, "Idempotency-Key": "key-err11-override-404"})
    assert gone.status_code == 404, gone.text
    bad = cl.put(f"/v1/projects/{pid}/findings/{missing}/override", json={"priority": "P9", "reason": "because it is"},
                 headers={**h, "Idempotency-Key": "key-err11-override-422"})
    assert bad.status_code == 422, bad.text


def test_the_disposition_route_answers_404_and_422_for_the_two_cases(flow_env) -> None:  # noqa: F811
    _eng, _store, login = flow_env
    cl, h = login("a")
    pid, _aid, _iid, _fin = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    missing = uuid.uuid4()
    gone = cl.put(f"/v1/projects/{pid}/findings/{missing}/disposition",
                  json={"state": "fixed", "reason": "because it is"},
                  headers={**h, "Idempotency-Key": "key-err11-disposition-404"})
    assert gone.status_code == 404, gone.text
    bad = cl.put(f"/v1/projects/{pid}/findings/{missing}/disposition",
                 json={"state": "nonsense", "reason": "because it is"},
                 headers={**h, "Idempotency-Key": "key-err11-disposition-422"})
    assert bad.status_code == 422, bad.text
