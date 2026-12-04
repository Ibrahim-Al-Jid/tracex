"""D5: which connection a scan pins, and what the run reads back.

The selection is the piece that turns "the account has a verified connection" into "this scan uses it". It is tested
on its own because both sides of the wire depend on it: the API creates the run with the id it returns, and the worker
resolves the secret through the row it reads back.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text

from helpers import make_world
from tracex.core.errors import NotFound, Unprocessable
from tracex.modules.model_connections import selection


def _connection(engine: Engine, account_id, provider: str = "openai", status: str = "ready",
                verified: str | None = "2026-12-01T10:00:00Z") -> uuid.UUID:
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO model_connections(account_id,provider,secret_ref,status,verified_at,revoked_at) "
                "VALUES (:a,:p,'secret://k',:s,CAST(:v AS timestamptz),"
                "CASE WHEN :s='revoked' THEN now() END) RETURNING id"
            ),
            {"a": account_id, "p": provider, "s": status, "v": verified},
        ).scalar_one()


def _pin(engine: Engine, account_id, connection_id):
    with engine.begin() as c:
        return selection.pin_for_scan(c, account_id, None if connection_id is None else str(connection_id))


def test_a_named_ready_connection_is_pinned_and_none_named_pins_none(engine: Engine) -> None:
    world = make_world(engine)
    _connection(engine, world["account_id"], "openai", verified="2026-11-01T10:00:00Z")
    named = _connection(engine, world["account_id"], "anthropic", verified="2026-10-02T10:00:00Z")
    chosen = _pin(engine, world["account_id"], named)
    assert chosen is not None and chosen.connection_id == named and chosen.provider == "anthropic"
    # opt-in: the account holds ready connections, and a scan that names none still uses none
    assert _pin(engine, world["account_id"], None) is None


def test_a_connection_that_could_not_send_a_request_is_refused(engine: Engine) -> None:
    """Pending, rejected, rate-limited and unavailable answer unprocessable; a revoked one answers not found."""
    world = make_world(engine)
    for status in ("pending_verification", "invalid", "rate_limited", "unavailable", "timeout"):
        refused = _connection(engine, world["account_id"], status=status, verified=None)
        with pytest.raises(Unprocessable):
            _pin(engine, world["account_id"], refused)
    with pytest.raises(NotFound):
        _pin(engine, world["account_id"], _connection(engine, world["account_id"], status="revoked", verified=None))
    with engine.begin() as c:  # a verification in progress is not usable either, and it carries its own claim fields
        verifying = c.execute(
            text(
                "INSERT INTO model_connections(account_id,provider,secret_ref,status,verification_attempt_id,"
                "verification_deadline) VALUES (:a,'openai','secret://k','verifying',gen_random_uuid(),"
                "now() + interval '1 minute') RETURNING id"
            ),
            {"a": world["account_id"]},
        ).scalar_one()
    with pytest.raises(Unprocessable):
        _pin(engine, world["account_id"], verifying)


def test_another_accounts_or_a_malformed_connection_is_not_found(engine: Engine) -> None:
    mine = make_world(engine)
    theirs = make_world(engine)
    other = _connection(engine, theirs["account_id"])
    with pytest.raises(NotFound):
        _pin(engine, mine["account_id"], other)
    with pytest.raises(NotFound):
        _pin(engine, mine["account_id"], "not-an-id")


def test_the_run_reads_back_the_connection_it_recorded(engine: Engine) -> None:
    world = make_world(engine)
    connection_id = _connection(engine, world["account_id"])
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET model_connection_id=:c WHERE id=:r"),
                  {"c": connection_id, "r": world["run_id"]})
    pinned = selection.pinned_for_run(engine, world["project_id"], world["run_id"])
    assert pinned is not None
    assert pinned.id == connection_id
    assert pinned.account_id == world["account_id"]
    assert pinned.provider == "openai"
    assert pinned.secret_ref == "secret://k"
    assert pinned.status == "ready"


def test_a_run_created_without_a_connection_reads_back_none(engine: Engine) -> None:
    """Every scan created before this column existed is this case, and it stays a deterministic-only scan."""
    world = make_world(engine)
    assert selection.pinned_for_run(engine, world["project_id"], world["run_id"]) is None
