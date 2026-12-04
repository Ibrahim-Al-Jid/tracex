"""D5: which connection a scan pins, and what the run reads back.

The selection is the piece that turns "the account has a verified connection" into "this scan uses it". It is tested
on its own because both sides of the wire depend on it: the API creates the run with the id it returns, and the worker
resolves the secret through the row it reads back.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Engine, text

from helpers import make_world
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


def test_the_newest_ready_connection_is_the_one_a_scan_pins(engine: Engine) -> None:
    world = make_world(engine)
    _connection(engine, world["account_id"], "openai", verified="2026-11-01T10:00:00Z")
    newest = _connection(engine, world["account_id"], "anthropic", verified="2026-12-02T10:00:00Z")
    with engine.begin() as c:
        chosen = selection.select_for_scan(c, world["account_id"])
    assert chosen is not None
    assert chosen.connection_id == newest
    assert chosen.provider == "anthropic"


def test_a_connection_that_could_not_send_a_request_is_never_pinned(engine: Engine) -> None:
    """Pending, rejected, verifying, rate-limited and revoked connections are all passed over."""
    world = make_world(engine)
    for status in ("pending_verification", "invalid", "rate_limited", "revoked", "unavailable", "timeout"):
        _connection(engine, world["account_id"], status=status, verified=None)
    with engine.begin() as c:  # a verification in progress is not usable either, and it carries its own claim fields
        c.execute(
            text(
                "INSERT INTO model_connections(account_id,provider,secret_ref,status,verification_attempt_id,"
                "verification_deadline) VALUES (:a,'openai','secret://k','verifying',gen_random_uuid(),"
                "now() + interval '1 minute')"
            ),
            {"a": world["account_id"]},
        )
    with engine.begin() as c:
        assert selection.select_for_scan(c, world["account_id"]) is None
    ready = _connection(engine, world["account_id"])
    with engine.begin() as c:
        chosen = selection.select_for_scan(c, world["account_id"])
    assert chosen is not None and chosen.connection_id == ready


def test_another_accounts_connection_is_not_available(engine: Engine) -> None:
    mine = make_world(engine)
    theirs = make_world(engine)
    _connection(engine, theirs["account_id"])
    with engine.begin() as c:
        assert selection.select_for_scan(c, mine["account_id"]) is None


def test_a_provider_narrows_the_choice_and_an_absent_one_answers_none(engine: Engine) -> None:
    world = make_world(engine)
    _connection(engine, world["account_id"], "openai")
    anthropic = _connection(engine, world["account_id"], "anthropic", verified="2026-11-01T10:00:00Z")
    with engine.begin() as c:
        chosen = selection.select_for_scan(c, world["account_id"], provider="anthropic")
        missing = selection.select_for_scan(c, world["account_id"], provider="gemini")
    assert chosen is not None and chosen.connection_id == anthropic
    assert missing is None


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
