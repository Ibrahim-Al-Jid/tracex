"""UNC-04: one in-flight request cannot be granted two reservations.

``SharedReviewBudget.try_reserve`` reads the request row with ``AND NOT open`` inside its ``target`` CTE and then
updates that same row with no ``open`` condition on the final ``UPDATE``. The duplicate guard in ``begin`` is what
normally stops two callers reaching a reservation for one request, so the case that matters is a caller that reserves
without an intervening ``begin``: if both callers are inside the statement before either commits, both pass the guard.

The ordering here is not a race the test hopes to win. A third connection holds the budget row's lock, so both
callers necessarily evaluate the request row and then block inside the charge; the test waits until the database
reports both of them waiting on a lock, then releases it. What happens next is the question the item asks: one
reservation or two, and how many call slots were spent.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from sqlalchemy import text

from helpers import make_world
from tracex.agents.models.budget import Reservation, SharedReviewBudget

TIMEOUT = 15.0


def _lock_waiters(engine: Any) -> int:
    """Backends waiting on a lock in this test's database, other than the one asking."""
    with engine.connect() as c:
        return c.execute(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()")).scalar_one()


def test_two_callers_reserving_one_request_spend_one_call_slot(engine: Any) -> None:
    world = make_world(engine)
    keys = {"p": world["project_id"], "r": world["run_id"]}
    budget = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000)
    request_id = uuid.uuid4()
    assert budget.begin(request_id) is True

    holder = engine.connect()
    held = holder.begin()
    holder.execute(text("UPDATE review_budgets SET calls=calls WHERE project_id=:p AND run_id=:r"), keys)

    start = threading.Barrier(2, timeout=TIMEOUT)
    outcomes: dict[str, Any] = {}

    def reserve(name: str) -> None:
        mine = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000)
        start.wait()
        try:
            outcomes[name] = mine.try_reserve(100, request_id)
        except Exception as exc:  # noqa: BLE001 - the outcome is what the test reads
            outcomes[name] = exc

    threads = [threading.Thread(target=reserve, args=(name,), name=name) for name in ("one", "two")]
    for thread in threads:
        thread.start()
    try:
        deadline = time.monotonic() + TIMEOUT
        while _lock_waiters(engine) < 2:
            assert time.monotonic() < deadline, "both callers never blocked on a lock, so the overlap was not set up"
            time.sleep(0.02)
    finally:
        held.rollback()
        holder.close()
    for thread in threads:
        thread.join(TIMEOUT)
        assert not thread.is_alive(), "a caller did not finish"

    granted = [o for o in outcomes.values() if isinstance(o, Reservation)]
    with engine.connect() as c:
        calls = c.execute(text("SELECT calls FROM review_budgets WHERE project_id=:p AND run_id=:r"), keys).scalar_one()
    assert len(granted) == 1, f"one request was granted {len(granted)} reservations: {outcomes}"
    assert calls == 1, f"one request spent {calls} call slots: {outcomes}"


def test_a_second_reservation_for_one_request_is_refused_without_a_second_charge(engine: Any) -> None:
    """UNC-04's guard, expressed as an answer rather than an exception: refused, and nothing charged twice.

    The gateway retries after an outage that kept its reservation, so a second reserve for the same request is an
    ordinary thing to attempt. It must be refused with its own reason, and the budget must not move.
    """
    world = make_world(engine)
    keys = {"p": world["project_id"], "r": world["run_id"]}
    budget = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000)
    request_id = uuid.uuid4()
    assert budget.begin(request_id) is True

    first = budget.try_reserve(100, request_id)
    assert isinstance(first, Reservation)
    with engine.connect() as c:
        after_first = c.execute(text(
            "SELECT calls, charged_tokens FROM review_budgets WHERE project_id=:p AND run_id=:r"), keys).one()

    second = budget.try_reserve(100, request_id)
    assert second == "already_reserved"
    with engine.connect() as c:
        after_second = c.execute(text(
            "SELECT calls, charged_tokens FROM review_budgets WHERE project_id=:p AND run_id=:r"), keys).one()

    assert (after_second.calls, after_second.charged_tokens) == (after_first.calls, after_first.charged_tokens)
    assert after_second.calls == 1 and after_second.charged_tokens == 100
