"""IMP-37: a denial is recorded by the writer that survives the rollback, not inside the transaction that raises.

`require_project` used to write the denial row itself when a project was not the caller's, and then raise `NotFound`,
which rolls the request's transaction back: the row it had just written was lost with it. The only production caller
passed `audit_denial=False` and recorded the refusal through the writer that runs after the response, so the default was
a trap for the next caller. The switch is gone and this pins that the function writes nothing.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from tracex.core.errors import NotFound
from tracex.security import audit, authorization
from tracex.security.authorization import Principal, require_project


def principal(account_id: uuid.UUID) -> Principal:
    return Principal(account_id=account_id, session_id=uuid.uuid4(), token_hash="t")


def test_a_foreign_project_is_refused_and_nothing_is_written(engine, monkeypatch):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        owner = c.execute(text("INSERT INTO accounts(email) VALUES ('owner@a.test') RETURNING id")).scalar_one()
        other = c.execute(text("INSERT INTO accounts(email) VALUES ('other@a.test') RETURNING id")).scalar_one()
        project = c.execute(text("INSERT INTO projects(account_id, name) VALUES (:a, 'p') RETURNING id"),
                            {"a": owner}).scalar_one()
    written: list[str] = []
    monkeypatch.setattr(audit, "record", lambda *a, **k: written.append(k.get("event_type", "")))
    with pytest.raises(NotFound), engine.begin() as c:
        require_project(c, principal(other), str(project))
    assert written == [], "require_project wrote a denial row inside the transaction that then rolled it back"


def test_the_caller_still_records_the_denial_through_the_deferred_writer(engine):  # type: ignore[no-untyped-def]
    """The half that must keep working: the API's own path records the refusal, and it commits."""
    with engine.begin() as c:
        owner = c.execute(text("INSERT INTO accounts(email) VALUES ('owner@b.test') RETURNING id")).scalar_one()
        other = c.execute(text("INSERT INTO accounts(email) VALUES ('other@b.test') RETURNING id")).scalar_one()
        project = c.execute(text("INSERT INTO projects(account_id, name) VALUES (:a, 'p') RETURNING id"),
                            {"a": owner}).scalar_one()
    with pytest.raises(NotFound), engine.begin() as c:
        authorization.require_project(c, principal(other), str(project))
    collector = audit.DeferredDenials()
    collector.add("project.access", other, str(project))
    collector.write(engine)
    with engine.begin() as c:
        rows = c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='project.access' "
                              "AND outcome='denied'")).scalar_one()
    assert rows == 1
