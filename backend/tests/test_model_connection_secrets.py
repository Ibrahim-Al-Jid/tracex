"""The key a model connection stores, against the row that has to land with it.

A connection is a stored key and a row that points at it, written in one request. The two failure shapes matter: a row
that does not land must not leave its key behind, and a key the request no longer needs must not outlive the request.
Cleanup is deliberately not allowed to fail the request, so what a failed cleanup leaves is an orphan the store owns,
never a connection pointing at a key that is gone.
"""

from __future__ import annotations

import logging

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config

from tracex.modules.model_connections import service


class RecordingStore:
    """A secret store that keeps what it was given, and can refuse to delete."""

    def __init__(self, refuse_delete: bool = False) -> None:
        self.values: dict[str, str] = {}
        self.deleted: list[str] = []
        self.refuse_delete = refuse_delete
        self.count = 0

    def put(self, value: str) -> str:
        self.count += 1
        ref = f"ref-{self.count}"
        self.values[ref] = value
        return ref

    def delete(self, ref: str) -> None:
        if self.refuse_delete:
            raise OSError("the store did not answer")
        self.deleted.append(ref)
        self.values.pop(ref, None)


@pytest.fixture()
def db(fresh_db_url: str):
    command.upgrade(alembic_config(fresh_db_url), "head")
    engine = create_engine(fresh_db_url)
    with engine.begin() as conn:
        account = conn.execute(text("INSERT INTO accounts(email) VALUES ('keys@x.test') RETURNING id")).scalar_one()
    yield engine, account
    engine.dispose()


def _rows(engine) -> list[tuple[str, str]]:
    """Every connection's stored reference and status, oldest first."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT secret_ref, status FROM model_connections ORDER BY created_at")).all()
    return [(str(row[0]), str(row[1])) for row in rows]


def test_a_key_written_before_a_failed_row_is_deleted_again(db) -> None:
    engine, account = db
    store = RecordingStore()
    conn = engine.connect()
    tx = conn.begin()
    service.create(conn, secrets=store, account_id=account, provider="openai", api_key="sk-synthetic-key", capability={})
    tx.rollback()
    service.finish_secret_changes(conn, store, committed=False)
    conn.close()

    assert store.values == {}, "a key whose row never landed must not be left in the store"
    assert _rows(engine) == []


def test_a_committed_rotation_drops_the_key_it_replaced(db) -> None:
    engine, account = db
    store = RecordingStore()
    with engine.begin() as conn:
        created = service.create(conn, secrets=store, account_id=account, provider="openai",
                                 api_key="sk-first", capability={})
        service.finish_secret_changes(conn, store, committed=True)
    with engine.begin() as conn:
        service.rotate(conn, secrets=store, account_id=account, connection_id=str(created.id), api_key="sk-second")
        service.finish_secret_changes(conn, store, committed=True)

    assert store.deleted == ["ref-1"], "the replaced key is the one that goes"
    assert list(store.values.values()) == ["sk-second"]
    assert _rows(engine) == [("ref-2", "pending_verification")]


def test_a_cleanup_that_fails_is_logged_and_leaves_the_connection_working(db, caplog) -> None:
    engine, account = db
    store = RecordingStore()
    with engine.begin() as conn:
        created = service.create(conn, secrets=store, account_id=account, provider="openai",
                                 api_key="sk-first", capability={})
    store.refuse_delete = True
    with caplog.at_level(logging.WARNING), engine.begin() as conn:
        service.rotate(conn, secrets=store, account_id=account, connection_id=str(created.id),
                       api_key="sk-second")
        service.finish_secret_changes(conn, store, committed=True)

    assert "Model connection secret cleanup failed." in caplog.text
    assert _rows(engine) == [("ref-2", "pending_verification")]
    assert list(store.values.values()) == ["sk-first", "sk-second"], "the orphan stays, the row still points at its key"


def test_a_revoke_drops_its_key_when_the_request_commits(db) -> None:
    engine, account = db
    store = RecordingStore()
    with engine.begin() as conn:
        created = service.create(conn, secrets=store, account_id=account, provider="openai",
                                 api_key="sk-first", capability={})
        service.finish_secret_changes(conn, store, committed=True)
    with engine.begin() as conn:
        service.revoke(conn, account_id=account, connection_id=str(created.id))
        service.finish_secret_changes(conn, store, committed=True)

    assert store.values == {}
    assert [status for _ref, status in _rows(engine)] == ["revoked"]
