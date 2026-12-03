"""What the shared rate limiter and the idempotency records cost (round five, item 2).

Both live in PostgreSQL, so every API process sees the same buckets and the same keys (ADR-016; migration 0006 moved
the buckets out of process memory, and idempotency records were never in memory). This module measures what that costs
a request, because the pool budget in docs/foundation/scale-budget.md is built on these two numbers:

* one rate-limit check is one statement in its own transaction, and it takes a second pooled connection while the
  request's own connection is open;
* a mutation pays one advisory lock and one record write on top of its own work.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import event, text
from tests.test_pagination import env  # noqa: F401  the API world this module measures

from tracex.security.rate_limit import DEFAULT_RULES, PostgresRateLimiter

CHECKS = 200


def _statements(eng, call):
    seen: list[str] = []
    listener = lambda conn, cur, stmt, *_: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        result = call()
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    return result, seen


def _peak_checkouts(eng, call) -> int:
    """The most connections the pool had checked out at once while ``call`` ran."""
    state = {"live": 0, "peak": 0}

    def checked_out(*_: Any) -> None:
        state["live"] += 1
        state["peak"] = max(state["peak"], state["live"])

    def checked_in(*_: Any) -> None:
        state["live"] -= 1

    event.listen(eng, "checkout", checked_out)
    event.listen(eng, "checkin", checked_in)
    try:
        call()
    finally:
        event.remove(eng, "checkout", checked_out)
        event.remove(eng, "checkin", checked_in)
    return state["peak"]


def test_one_rate_limit_check_is_one_statement_in_its_own_transaction(env) -> None:  # noqa: F811
    eng, _, _ = env
    limiter = PostgresRateLimiter(eng, DEFAULT_RULES)

    def checks() -> None:
        for i in range(CHECKS):
            limiter.check("mutation", f"account-{i}")  # a fresh key each time, so nothing is refused

    _, seen = _statements(eng, checks)
    bucket_statements = [s for s in seen if "rate_limit_buckets" in s]
    # One spend per check, and nothing else: the sweep only fires every 256th call.
    assert len(bucket_statements) == CHECKS, f"{len(bucket_statements)} bucket statements for {CHECKS} checks"
    started = time.perf_counter()
    checks()
    per_check_ms = (time.perf_counter() - started) / CHECKS * 1000
    print(f"\none rate-limit check: 1 statement, {per_check_ms:.3f} ms (mean of {CHECKS})")
    assert per_check_ms < 20  # a sanity bound, not a target


def test_a_check_takes_a_second_connection_while_the_request_holds_one(env) -> None:  # noqa: F811
    eng, _, _ = env
    limiter = PostgresRateLimiter(eng, DEFAULT_RULES)

    def request_holding_a_connection() -> None:
        with eng.connect() as request_connection:  # what a request holds while its transaction is open
            request_connection.execute(text("SELECT 1"))
            limiter.check("login", "client-1")

    peak = _peak_checkouts(eng, request_holding_a_connection)
    # The check runs in its own transaction, so it needs a connection of its own: two at once, not one.
    assert peak == 2, f"peak {peak} connections during a check under an open request"


def test_a_mutation_pays_for_the_limiter_and_its_idempotency_record(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    body = {"name": "p"}
    r, seen = _statements(eng, lambda: client.post("/v1/projects", json=body, headers={**headers, "Idempotency-Key": "measure-key-0001"}))
    assert r.status_code == 201, r.text
    bucket = [s for s in seen if "rate_limit_buckets" in s]
    records = [s for s in seen if "idempotency_records" in s]
    locks = [s for s in seen if "pg_advisory" in s.lower()]
    print(f"\nPOST /v1/projects: {len(seen)} statements, {len(bucket)} bucket, {len(records)} idempotency, {len(locks)} advisory lock")
    assert len(bucket) == 1 and len(records) >= 1 and len(locks) >= 1
