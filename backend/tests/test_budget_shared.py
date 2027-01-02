"""The review budget's ceilings and duplicate guard, in one process and across two.

``ReviewBudget`` keeps its accounting in the memory of one process. ``SharedReviewBudget`` keeps the
same accounting in ``review_budgets`` and ``model_requests``, which is what makes the 12-call and
24,000-token ceilings and the duplicate-request guard hold when a second process holds the same
review. The behaviour suite below runs against both, so the two implementations cannot drift apart;
the cross-process tests at the end use two budgets over one database, which is what the process-local
budget cannot do.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from helpers import make_world
from tracex.agents.models.budget import Reservation, ReviewBudget, SharedReviewBudget
from tracex.infrastructure.jobs import leases


@pytest.fixture(params=["process", "shared"])
def budget_factory(request: pytest.FixtureRequest, engine: Any) -> Callable[[int, int], ReviewBudget]:
    """A budget with the given ceilings, from each implementation."""
    if request.param == "process":
        return lambda calls, tokens: ReviewBudget(calls, tokens)
    world = make_world(engine)
    return lambda calls, tokens: SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, calls, tokens)


def test_the_call_ceiling_refuses_the_next_call(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(2, 10_000)
    for _ in range(2):
        request_id = uuid.uuid4()
        assert b.begin(request_id) is True
        assert isinstance(b.try_reserve(10, request_id), Reservation)
    third = uuid.uuid4()
    assert b.begin(third) is True
    assert b.try_reserve(10, third) == "call_limit"
    assert b.exhausted is True


def test_the_token_ceiling_refuses_a_call_that_would_pass_it(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    first, second = uuid.uuid4(), uuid.uuid4()
    b.begin(first)
    assert isinstance(b.try_reserve(80, first), Reservation)
    b.begin(second)
    assert b.try_reserve(30, second) == "token_limit"
    assert b.remaining_tokens == 20


def test_a_stopped_review_dispatches_nothing(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    b.stop()
    request_id = uuid.uuid4()
    b.begin(request_id)
    assert b.try_reserve(10, request_id) == "stopped"
    assert b.stopped is True


def test_a_request_in_flight_cannot_be_begun_again(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    request_id = uuid.uuid4()
    assert b.begin(request_id) is True
    assert b.begin(request_id) is False


def test_a_completed_request_cannot_be_begun_again(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    request_id = uuid.uuid4()
    b.begin(request_id)
    b.complete(request_id)
    assert b.begin(request_id) is False


def test_a_failed_request_may_be_retried(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    request_id = uuid.uuid4()
    b.begin(request_id)
    b.fail(request_id)
    assert b.begin(request_id) is True


def test_reopening_a_completed_request_lets_it_be_retried(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 100)
    request_id = uuid.uuid4()
    b.begin(request_id)
    b.complete(request_id)
    b.reopen(request_id)
    assert b.begin(request_id) is True


def test_settling_replaces_the_reservation_with_the_reported_usage(
    budget_factory: Callable[[int, int], ReviewBudget],
) -> None:
    b = budget_factory(10, 1_000)
    request_id = uuid.uuid4()
    b.begin(request_id)
    reservation = b.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    b.settle(reservation, 60, Decimal("0.25"))
    assert b.usage.charged_tokens == 60
    assert b.remaining_tokens == 940
    assert b.usage.cost == Decimal("0.25")
    assert b.stopped is False


def test_an_overshoot_stops_the_review(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 1_000)
    request_id = uuid.uuid4()
    b.begin(request_id)
    reservation = b.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    b.settle(reservation, 150)
    assert b.usage.charged_tokens == 150
    assert b.stopped is True


def test_a_second_settle_does_not_move_the_charge(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 1_000)
    request_id = uuid.uuid4()
    b.begin(request_id)
    reservation = b.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    b.settle(reservation, 100)
    b.settle(reservation, 500)
    assert b.usage.charged_tokens == 100


def test_release_gives_the_tokens_back_and_keeps_the_call(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 1_000)
    request_id = uuid.uuid4()
    b.begin(request_id)
    reservation = b.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    b.release(reservation)
    assert b.remaining_tokens == 1_000
    assert b.usage.calls == 1


def test_abandon_gives_back_the_tokens_and_the_call(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 1_000)
    request_id = uuid.uuid4()
    b.begin(request_id)
    reservation = b.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    b.abandon(reservation)
    assert b.remaining_tokens == 1_000
    assert b.usage.calls == 0


def test_a_presumed_call_is_added_to_the_account_it_lands_on(
        budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    """A worker that died before recording a call leaves an account that has to carry it anyway.

    The presumption is added to what the budget already holds, never assigned over it: the account it lands on
    is the one that survived the crash, and replacing it would refund every call in it.
    """
    b = budget_factory(10, 10_000)
    b.presume(1, 2_000)
    usage = b.usage
    assert (usage.calls, usage.charged_tokens) == (1, 2_000)
    b.presume(1, 500)
    usage = b.usage
    assert (usage.calls, usage.charged_tokens) == (2, 2_500)


def test_a_negative_presumption_is_refused(budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    b = budget_factory(10, 10_000)
    with pytest.raises(ValueError):
        b.presume(-1, 0)
    with pytest.raises(ValueError):
        b.presume(0, -1)


def test_only_a_ledger_can_say_which_of_its_calls_never_reported(
        budget_factory: Callable[[int, int], ReviewBudget]) -> None:
    """A process-local budget keeps no ledger, so it reports nothing and the worker's usage-based seed is the account."""
    b = budget_factory(10, 10_000)
    assert b.unreserved_dispatches() == 0
    assert b.resume_dispatches() is False


def test_a_budget_whose_job_row_is_gone_still_answers(engine: Any) -> None:
    """A lease names a job; a job that is not there has no rival, so the accounting it guards may still be written."""
    world = make_world(engine)
    b = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 10, 10_000,
                           lease=(uuid.uuid4(), 1))
    b.stop()
    assert b.stopped is True


def test_an_attempt_that_lost_the_lease_writes_nothing(engine: Any) -> None:
    """The claim that took the lease away owns the review; the attempt it replaced must not move the ledger."""
    world = make_world(engine, with_job=True)
    with engine.begin() as c:
        job_id = c.execute(text("SELECT id FROM jobs")).scalar_one()
        # The shape a reclaim leaves: the same job, leased again under a newer generation by another worker. The
        # lease columns are set with it because the table refuses a leased job without a lease_until.
        c.execute(text("UPDATE jobs SET state='leased', lease_generation=2, leased_by='w2', "
                       "lease_until=now() + interval '1 hour', heartbeat_at=now() WHERE id=:i"), {"i": job_id})
    b = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 10, 10_000, lease=(job_id, 1))
    request_id = uuid.uuid4()
    b.complete(request_id)
    b.fail(request_id)
    b.reopen(request_id)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM model_requests")).scalar_one() == 0


def test_a_reservation_is_needed_before_a_charge(engine: Any) -> None:
    world = make_world(engine)
    b = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 10, 1_000)
    with pytest.raises(RuntimeError):
        b.try_reserve(100, uuid.uuid4())


# --- two processes, one review ----------------------------------------------------------------


def _two_budgets(engine: Any, calls: int, tokens: int, attempt: int = 1) -> tuple[SharedReviewBudget, SharedReviewBudget]:
    world = make_world(engine)
    first = SharedReviewBudget(engine, world["project_id"], world["run_id"], attempt, calls, tokens)
    second = SharedReviewBudget(engine, world["project_id"], world["run_id"], attempt, calls, tokens)
    return first, second


def test_two_processes_share_one_call_ceiling(engine: Any) -> None:
    """A 12-call ceiling is 12 calls in total, not 12 in each process."""
    first, second = _two_budgets(engine, 12, 24_000)
    made = 0
    for budget in (first, second):
        for _ in range(6):
            request_id = uuid.uuid4()
            assert budget.begin(request_id) is True
            assert isinstance(budget.try_reserve(100, request_id), Reservation)
            made += 1
    assert made == 12
    request_id = uuid.uuid4()
    assert second.begin(request_id) is True
    assert second.try_reserve(100, request_id) == "call_limit"
    assert first.exhausted is True and second.exhausted is True


def test_two_processes_share_one_token_ceiling(engine: Any) -> None:
    first, second = _two_budgets(engine, 12, 1_000)
    request_id = uuid.uuid4()
    first.begin(request_id)
    assert isinstance(first.try_reserve(700, request_id), Reservation)
    other = uuid.uuid4()
    second.begin(other)
    assert second.try_reserve(400, other) == "token_limit"
    assert second.remaining_tokens == 300


def test_the_duplicate_guard_holds_across_processes(engine: Any) -> None:
    """The request the first process is running cannot be begun a second time by another one."""
    first, second = _two_budgets(engine, 12, 24_000)
    request_id = uuid.uuid4()
    assert first.begin(request_id) is True
    assert second.begin(request_id) is False
    first.complete(request_id)
    assert second.begin(request_id) is False
    first.reopen(request_id)
    assert second.begin(request_id) is True


def test_a_restore_sets_the_durable_account(engine: Any) -> None:
    """The restored budget carries the account the durable rows add up to, not a merge with the old row."""
    first, second = _two_budgets(engine, 12, 24_000)
    first.restore(3, 300, Decimal("1.5"), 2)
    assert (first.usage.calls, first.usage.charged_tokens, first.usage.cost) == (3, 300, Decimal("1.5"))
    second.restore(5, 900)
    assert (first.usage.calls, first.usage.charged_tokens) == (5, 900)
    assert first.usage.cost is None, "a restore that carries no cost leaves the review with no recorded cost"


def test_a_restore_closes_a_reservation_the_old_attempt_left_open(engine: Any) -> None:
    """A reservation an attempt died holding is closed by the next attempt's restore, so it cannot be
    settled again on top of the account that already includes its call."""
    world = make_world(engine)
    first = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000)
    request_id = uuid.uuid4()
    first.begin(request_id)
    held = first.try_reserve(2_000, request_id)
    assert isinstance(held, Reservation)
    resumed = SharedReviewBudget(engine, world["project_id"], world["run_id"], 2, 12, 24_000)
    resumed.restore(1, 100)
    assert (resumed.usage.calls, resumed.usage.charged_tokens) == (1, 100)
    first.settle(held, 2_000)
    assert (resumed.usage.calls, resumed.usage.charged_tokens) == (1, 100), "the closed reservation moves nothing"


def test_a_stopped_flag_survives_into_the_next_process(engine: Any) -> None:
    first, second = _two_budgets(engine, 12, 24_000)
    first.stop()
    assert second.stopped is True
    request_id = uuid.uuid4()
    assert second.begin(request_id) is True
    assert second.try_reserve(100, request_id) == "stopped"


def test_the_worker_builds_the_shared_budget(engine: Any) -> None:
    """The review path uses the durable budget, not the process-local one: this is the wiring guard."""
    from tracex.core.limits import load_limits
    from tracex.engine.run import _restored_budget

    make_world(engine, with_job=True)
    with engine.begin() as c:
        job = leases.claim_next(c, "w1", datetime.now(UTC), 60)
    assert isinstance(job, leases.ClaimedJob)
    budget = _restored_budget(engine, job, load_limits())
    assert isinstance(budget, SharedReviewBudget), "the review must not fall back to a process-local budget"


def test_a_new_attempt_may_dispatch_a_request_the_old_one_finished(engine: Any) -> None:
    """A request id is stable across attempts of a review. The attempt that owned it is gone, so the next
    attempt dispatches it again, and what the old attempt spent is still charged."""
    world = make_world(engine)
    first = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000)
    request_id = uuid.uuid4()
    assert first.begin(request_id) is True
    reservation = first.try_reserve(100, request_id)
    assert isinstance(reservation, Reservation)
    first.settle(reservation, 100)
    first.complete(request_id)
    resumed = SharedReviewBudget(engine, world["project_id"], world["run_id"], 2, 12, 24_000)
    assert resumed.begin(request_id) is True, "the resumed attempt owns a new dispatch of the same request"
    assert isinstance(resumed.try_reserve(100, request_id), Reservation)
    assert resumed.usage.charged_tokens == 200, "the old attempt's charge is not refunded"


def test_a_restore_is_refused_when_the_attempt_no_longer_holds_the_lease(engine: Any) -> None:
    """A restore replaces the counters, so it must not run over an attempt that is still live.

    The review's lease is the guard: the attempt that took it away has a newer generation, and the older
    one is refused instead of overwriting the counters the newer one is spending.
    """
    world = make_world(engine, with_job=True)
    with engine.begin() as c:
        job = leases.claim_next(c, "w1", datetime.now(UTC), 60)
    assert isinstance(job, leases.ClaimedJob)
    live = SharedReviewBudget(engine, world["project_id"], world["run_id"], 1, 12, 24_000,
                              lease=(job.job_id, job.generation))
    live.restore(2, 200)
    with engine.begin() as c:  # the lease is reclaimed by a second worker
        stale = leases.claim_next(c, "w2", datetime.now(UTC) + timedelta(minutes=5), 60)
    assert isinstance(stale, leases.ClaimedJob) and stale.generation != job.generation
    with pytest.raises(RuntimeError):
        live.restore(1, 50)
    assert live.usage.calls == 2 and live.usage.charged_tokens == 200, "the refused restore moved nothing"
    winner = SharedReviewBudget(engine, world["project_id"], world["run_id"], 2, 12, 24_000,
                                lease=(stale.job_id, stale.generation))
    winner.restore(2, 200)
    assert winner.usage.calls == 2


def test_retry_cannot_be_refunded_by_a_late_release_of_the_first_reservation(engine: Any) -> None:
    first, second = _two_budgets(engine, 3, 1_000)
    request_id = uuid.uuid4()
    assert first.begin(request_id)
    initial = first.try_reserve(400, request_id)
    assert isinstance(initial, Reservation)
    first.release(initial)  # definitive refusal, the call counts but its tokens are returned
    retry = second.try_reserve(300, request_id)
    assert isinstance(retry, Reservation)
    assert retry.serial != initial.serial
    first.release(initial)
    first.abandon(initial)
    first.settle(initial, 999)
    assert (second.usage.calls, second.usage.charged_tokens, second.stopped) == (2, 300, False)
    second.settle(retry, 80)
    assert (second.usage.calls, second.usage.charged_tokens) == (2, 80)


def test_reclaim_fences_old_reservations_even_before_the_winner_resumes(engine: Any) -> None:
    world = make_world(engine, with_job=True)
    now = datetime.now(UTC)
    with engine.begin() as c:
        job = leases.claim_next(c, "w1", now, 60)
    assert isinstance(job, leases.ClaimedJob)
    first = SharedReviewBudget(engine, world["project_id"], world["run_id"], job.attempt, 2, 1_000,
                               lease=(job.job_id, job.generation))
    held = first.reserve(700)
    assert held is not None
    with engine.begin() as c:
        winner = leases.claim_next(c, "w2", now + timedelta(minutes=2), 60)
    assert isinstance(winner, leases.ClaimedJob)
    first.abandon(held)
    first.settle(held, 5)
    first.stop()
    assert first.reserve(10) is None
    assert not first.begin(uuid.uuid4())
    with pytest.raises(RuntimeError):
        first.resume_dispatches()
    current = SharedReviewBudget(engine, world["project_id"], world["run_id"], winner.attempt, 2, 1_000,
                                 lease=(winner.job_id, winner.generation))
    assert current.resume_dispatches()
    first.release(held)
    assert (current.usage.calls, current.remaining_tokens, current.stopped) == (1, 300, False)
    assert current.reserve(301) is None
    assert current.reserve(300) is not None
    assert current.exhausted
