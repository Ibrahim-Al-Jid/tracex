"""Audit retention by partition drop (Ibrahim Hamdy's decision, 2026-12-05; ADR-027, ADR-034).

`audit_events` is immutable by trigger: a row cannot be deleted, and that does not change. The
window is honoured by dropping whole month partitions whose range has ended, which is a schema operation rather than a
row delete. What is pinned here: an in-window row still cannot be deleted, an out-of-window partition disappears with
its rows, a second pass drops nothing, a window below the floor drops nothing, and the pass keeps the months ahead
open so an insert can never land outside a partition.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from tests.test_foundation_units import NOW
from tests.test_maintenance import env  # noqa: F401,F811  the real-Postgres world this pass runs in

from tracex.core.errors import Unavailable
from tracex.core.limits import load_limits
from tracex.modules.maintenance.service import (
    AUDIT_RETENTION_FLOOR_DAYS,
    _month_start,
    drop_expired_partitions,
    ensure_partitions,
    expire_audit_events,
)
from tracex.security import audit

LIMITS = load_limits()


def _audit_event(engine, when) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO audit_events(event_type, request_id, outcome, occurred_at) "
                       "VALUES ('test.event', 'req-1', 'allowed', :t)"), {"t": when})


def _partition_exists(engine, name: str) -> bool:
    with engine.connect() as c:
        return c.execute(text("SELECT to_regclass(:n)"), {"n": name}).scalar() is not None


def _count(engine, table: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


def test_an_in_window_row_still_cannot_be_deleted(env) -> None:  # noqa: F811
    """The invariant is what the partition approach exists to preserve, so it is asserted directly."""
    engine, _, _ = env
    ensure_partitions(engine, NOW)  # the months the pass keeps open, as a running deployment has them
    _audit_event(engine, NOW)
    with pytest.raises(IntegrityError, match="immutable"), engine.begin() as c:
        c.execute(text("DELETE FROM audit_events WHERE request_id='req-1'"))


def test_a_partition_outside_the_window_disappears_and_the_current_one_stays(env) -> None:  # noqa: F811
    engine, _, _ = env
    ensure_partitions(engine, NOW)  # the months the pass keeps open, as a running deployment has them
    old_month = _month_start(NOW, -20)  # well outside a 365-day window
    old_name = f"audit_events_{old_month:%Y_%m}"
    with engine.begin() as c:
        c.execute(text(f"CREATE TABLE {old_name} PARTITION OF audit_events "
                       f"FOR VALUES FROM ('{old_month.isoformat()}') TO ('{_month_start(NOW, -19).isoformat()}')"))
    _audit_event(engine, old_month + timedelta(days=1))
    _audit_event(engine, NOW)
    assert _count(engine, "audit_events") == 2

    assert drop_expired_partitions(engine, LIMITS, NOW, table="audit_events") == 1

    assert not _partition_exists(engine, old_name)
    assert _count(engine, "audit_events") == 1
    # The current partition is untouched, so a second pass has nothing to drop: the drop is idempotent.
    assert drop_expired_partitions(engine, LIMITS, NOW, table="audit_events") == 0


def test_a_partition_that_straddles_the_cutoff_is_kept(env) -> None:  # noqa: F811
    """Only a partition whose whole range has ended goes: the month that holds the cutoff stays, rows and all."""
    engine, _, _ = env
    ensure_partitions(engine, NOW)  # the months the pass keeps open, as a running deployment has them
    month = _month_start(NOW - timedelta(days=LIMITS.audit_retention_days))
    name = f"audit_events_{month:%Y_%m}"
    if not _partition_exists(engine, name):
        with engine.begin() as c:
            c.execute(text(f"CREATE TABLE {name} PARTITION OF audit_events "
                           f"FOR VALUES FROM ('{month.isoformat()}') "
                           f"TO ('{_month_start(NOW - timedelta(days=LIMITS.audit_retention_days - 31)).isoformat()}')"))
    _audit_event(engine, month)
    assert drop_expired_partitions(engine, LIMITS, NOW, table="audit_events") == 0
    assert _count(engine, "audit_events") == 1


def test_a_window_below_the_floor_drops_nothing(env) -> None:  # noqa: F811
    engine, _, _ = env
    ensure_partitions(engine, NOW)  # the months the pass keeps open, as a running deployment has them
    old_month = _month_start(NOW, -20)
    name = f"audit_events_{old_month:%Y_%m}"
    with engine.begin() as c:
        c.execute(text(f"CREATE TABLE {name} PARTITION OF audit_events "
                       f"FOR VALUES FROM ('{old_month.isoformat()}') TO ('{_month_start(NOW, -19).isoformat()}')"))
    too_short = LIMITS.model_copy(update={"audit_retention_days": AUDIT_RETENTION_FLOOR_DAYS - 1})
    assert expire_audit_events(engine, too_short, NOW) == 0
    assert _partition_exists(engine, name)


def test_the_pass_keeps_the_months_ahead_open(env) -> None:  # noqa: F811
    """An insert must never land outside a partition, so the current month and the two after it are created."""
    engine, _, _ = env
    ensure_partitions(engine, NOW)  # the months the pass keeps open, as a running deployment has them
    ensure_partitions(engine, NOW)
    for offset in (0, 1, 2):
        assert _partition_exists(engine, f"audit_events_{_month_start(NOW, offset):%Y_%m}")
    # Idempotent: everything it needs already exists, so a second call creates nothing.
    assert ensure_partitions(engine, NOW) == 0


def _drop_current_month(engine) -> str:
    """Drop this month's partition, the state a deployment reaches when the maintenance pass stops running."""
    with engine.begin() as c:
        now = c.execute(text("SELECT now()")).scalar_one()
    name = f"audit_events_{now:%Y_%m}"
    with engine.begin() as c:
        c.execute(text(f"DROP TABLE IF EXISTS {name}"))
    return name


def test_readiness_says_not_ready_when_the_current_partition_is_gone(env) -> None:  # noqa: F811
    """TX-039: the probe used to answer "ready" for a deployment that refuses every audited request.

    `SELECT 1` succeeds whether or not the month's partition exists, so the service looked healthy and then failed on
    use - a sign-in among them, because a sign-in is audited.
    """
    from tracex.infrastructure.observability import health as health_mod

    eng, _store, login = env
    client, headers = login("ready")
    assert client.get("/v1/health/ready").status_code == 200
    name = _drop_current_month(eng)
    answer = client.get("/v1/health/ready")
    assert answer.status_code == 503
    body = answer.json()
    assert body["status"] == "not_ready"
    assert name in body["reason"] and "maintenance" in body["reason"], body
    # And the reason is the one the module gives, so the probe and the pass cannot disagree about what is missing.
    assert health_mod.readiness(eng) == body["reason"]


def test_an_audited_request_with_no_partition_answers_503_and_not_a_database_error(env) -> None:  # noqa: F811
    """The request that meets the fault is refused in the API's own words, not with PostgreSQL's."""
    eng, _store, login = env
    client, headers = login("audit")
    _drop_current_month(eng)
    # A write that records its own audit event in the request's transaction, so the insert meets the missing partition.
    answer = client.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=headers)
    assert answer.status_code == 503, answer.text
    body = answer.json()
    assert body["code"] == "unavailable", body
    assert body["retryable"] is True, body
    assert "partition" in body["message"], body


def test_an_insert_that_finds_no_partition_is_refused_in_the_apis_words() -> None:
    """TX-039's second half, at the one place that writes: PostgreSQL's own error never reaches the caller.

    The route-level test proves the answer a person sees; this proves the branch that decides it, including that any
    other database failure still propagates untouched rather than being reported as a missing partition.
    """
    from sqlalchemy.exc import DBAPIError  # noqa: PLC0415 - only this test builds one by hand

    class NoPartition:
        def execute(self, *_a: object, **_k: object) -> None:
            raise DBAPIError("INSERT INTO audit_events", {},
                             Exception('no partition of relation "audit_events_2026_12" found for row'))

    with pytest.raises(Unavailable) as raised:
        audit.record(NoPartition(), event_type="scan.create", outcome="allowed")  # type: ignore[arg-type]
    assert "partition" in str(raised.value)

    class OtherFault:
        def execute(self, *_a: object, **_k: object) -> None:
            raise DBAPIError("INSERT INTO audit_events", {}, Exception("connection lost"))

    with pytest.raises(DBAPIError):
        audit.record(OtherFault(), event_type="scan.create", outcome="allowed")  # type: ignore[arg-type]
