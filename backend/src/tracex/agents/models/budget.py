"""Thread-safe accounting shared by the specialists of one review.

Two ceilings apply to a review:

* ``call_limit`` counts dispatched generation calls. Retries of the same logical request are
  separate calls; the input-token count before a call does not consume a slot, because it is a
  free-of-charge metadata request that never produces output.
* ``token_limit`` caps charged tokens. Every dispatched call reserves its counted (or estimated)
  input plus the configured output cap before it goes out, and the reservation is reconciled
  against reported usage when the provider answers.

A definitive rejection (the provider refused the request with a 4xx status other than 408, so it did
no work) releases its reservation. Any other outcome keeps it, because the provider may still bill for
it: a timeout, a dropped connection, a 408 and every 5xx. A completed answer that reports zero usage is
also unknown and keeps its reservation. A call whose reported usage exceeds its reservation stops the review.

Each logical request carries a stable UUID. A retry of the same UUID is allowed only after the
previous attempt failed; a duplicate of an in-flight or completed request is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from threading import Lock
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, Engine, text

RequestState = Literal["in_flight", "completed", "failed"]
RefusalReason = Literal["stopped", "call_limit", "token_limit", "already_reserved"]


@dataclass(frozen=True)
class BudgetUsage:
    calls: int
    charged_tokens: int
    cost: Decimal | None


@dataclass(frozen=True)
class Reservation:
    """A charged token reservation for one dispatched call.

    ``serial`` identifies the reservation within its budget, so a second ``release`` or ``abandon``
    of the same reservation cannot return a slot or tokens that another in-flight call holds. It is a
    counter in the process-local budget and the ``model_requests`` row id in the shared one.
    """

    tokens: int
    serial: Any = 0


class ReviewBudget:
    def __init__(self, call_limit: int, token_limit: int) -> None:
        self.call_limit = call_limit
        self.token_limit = token_limit
        self._lock = Lock()
        self._calls = 0
        self._serial = 0
        self._open: set[int] = set()
        self._charged = 0
        self._cost = Decimal(0)
        self._costed_calls = 0
        self._stopped = False
        self._requests: dict[UUID, RequestState] = {}

    @property
    def remaining_tokens(self) -> int:
        """How many charged tokens the review can still afford."""
        with self._lock:
            return max(0, self.token_limit - self._charged)

    @property
    def stopped(self) -> bool:
        """True once a call reported more than it reserved, or accounting could not be recorded: no further call is made."""
        with self._lock:
            return self._stopped

    def stop(self) -> None:
        """Hard-stop the review's model spending. A review that cannot trust its accounting does not dispatch again."""
        with self._lock:
            self._stopped = True

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self._stopped or self._calls >= self.call_limit

    def begin(self, request_id: UUID) -> bool:
        """Register a logical request. False when it is already in flight or completed."""
        with self._lock:
            if self._requests.get(request_id) in {"in_flight", "completed"}:
                return False
            self._requests[request_id] = "in_flight"
            return True

    def complete(self, request_id: UUID) -> None:
        with self._lock:
            self._requests[request_id] = "completed"

    def fail(self, request_id: UUID) -> None:
        with self._lock:
            if self._requests.get(request_id) == "in_flight":
                self._requests[request_id] = "failed"

    def reopen(self, request_id: UUID) -> None:
        """Let a completed request be retried, for an answer its caller never received.

        The charge for the answer stays: the call was made and billed. Only the duplicate guard moves.
        """
        with self._lock:
            if self._requests.get(request_id) == "completed":
                self._requests[request_id] = "failed"

    def reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | None:
        """Charge one call slot and its token reservation, or refuse when a ceiling is reached."""
        result = self.try_reserve(tokens, request_id)
        return result if isinstance(result, Reservation) else None

    def try_reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | RefusalReason:
        """Like ``reserve``, but a refusal says why: the review was stopped, the call limit or the token limit.

        ``request_id`` names the logical request the reservation belongs to. This budget keeps its
        reservations in a set and does not need it; :class:`SharedReviewBudget` records the
        reservation on the request's own row, so there it is required.
        """
        with self._lock:
            if self._stopped:
                return "stopped"
            if self._calls >= self.call_limit:
                return "call_limit"
            if self._charged + tokens > self.token_limit:
                return "token_limit"
            self._calls += 1
            self._charged += tokens
            self._serial += 1
            self._open.add(self._serial)
            return Reservation(tokens, self._serial)

    def release(self, reservation: Reservation) -> None:
        """Give back a reservation whose call the provider definitively did not serve."""
        with self._lock:
            if not self._close(reservation):
                return
            self._charged -= reservation.tokens

    def abandon(self, reservation: Reservation) -> None:
        """Give back a reservation for an attempt that never reached the provider at all.

        Unlike ``release``, this also returns the call slot. The call was never dispatched, so it must
        not count against the review's call limit, must not write a usage row and must not be reported
        as a call the review made. A dispatched call keeps its slot even when the provider rejected it.
        """
        with self._lock:
            if not self._close(reservation):
                return
            self._charged -= reservation.tokens
            self._calls -= 1

    def settle(self, reservation: Reservation, reported: int, cost: Decimal | None = None) -> None:
        """Replace a reservation with the usage the provider reported."""
        with self._lock:
            if not self._close(reservation):
                # Already released, abandoned or settled: a second settle must not move the charge, and a
                # settle after an abandon must not take the review below what its other calls hold.
                return
            self._charged += reported - reservation.tokens
            if reported > reservation.tokens:
                self._stopped = True
            if cost is not None:
                self._cost += cost
                self._costed_calls += 1

    def _close(self, reservation: Reservation) -> bool:
        """Mark a reservation finished; False when it was already released, abandoned or settled."""
        if reservation.serial not in self._open:
            return False
        self._open.discard(reservation.serial)
        return True

    def restore(self, calls: int, charged_tokens: int, cost: Decimal | None = None, costed_calls: int = 0,
                stopped: bool = False) -> None:
        """Seed the counters from the durable ``model_usage`` rows of earlier attempts of the same review.

        The budget is in memory, so a review resumed under a new lease would otherwise get the full
        limits again and the calls a crashed attempt already dispatched would be spendable twice. The
        worker seeds the new budget from the stored rows before any unit dispatches, so the call and
        token ceilings bind across attempts exactly as they bind within one. Restoring into a budget
        that has already been used is a programming error and raises, because silently merging two
        accountings could only undercount.
        """
        if calls < 0 or charged_tokens < 0 or costed_calls < 0:
            raise ValueError("restored accounting cannot be negative")
        with self._lock:
            if self._calls or self._charged or self._requests or self._open:
                raise RuntimeError("a budget can only be restored before its first request")
            self._calls = calls
            self._charged = charged_tokens
            self._stopped = stopped
            if cost is not None and costed_calls:
                self._cost = cost
                self._costed_calls = costed_calls

    @property
    def usage(self) -> BudgetUsage:
        with self._lock:
            return BudgetUsage(self._calls, self._charged, self._cost if self._costed_calls else None)


class SharedReviewBudget(ReviewBudget):
    """The same accounting, kept in the database so the ceilings hold across processes.

    ``ReviewBudget`` is the process-local one: a lock, five counters and a dict of request ids. It is
    correct inside one process and invisible to the next, so two processes that hold the same review
    each get the full ceilings and neither knows the other's requests. This class keeps the same
    interface and replaces every piece of state with a row: one ``review_budgets`` row per run for the
    ceilings and the spend, one ``model_requests`` row per dispatched attempt for the reservation and
    the request's state.

    Two properties make it hold across processes:

    * the ceilings are enforced by the ``UPDATE`` that spends the call, in the same statement, so the
      database refuses the call that would pass a ceiling. A counter read earlier cannot go stale;
    * the duplicate guard is a partial unique index over (run, attempt, request id), so a request that
      is in flight or completed cannot be begun a second time anywhere within the attempt, and a retry
      after a failure appends a new row. The attempt is part of the key because a request id is stable
      across attempts of the same review: the attempt that owned it is gone, and what it spent stays in
      ``review_budgets``, so a resumed attempt may dispatch that request again.

    Every transition is one short transaction on its own connection, so no pooled connection is held
    while a model call is in flight. It subclasses :class:`ReviewBudget` for the interface only: no
    method and no attribute of the process-local implementation is used, and
    ``tests/test_budget_shared.py`` runs one behaviour suite against both so they cannot drift apart.
    """

    def __init__(self, engine: Engine, project_id: Any, run_id: Any, attempt: int, call_limit: int,
                 token_limit: int, lease: tuple[Any, int] | None = None) -> None:
        self.call_limit = call_limit
        self.token_limit = token_limit
        self._engine = engine
        self._attempt = attempt
        self._lease = lease  # (job id, lease generation) when this budget belongs to a claimed job
        self._keys = {"p": project_id, "r": run_id}
        self._ensure_row()

    def _ensure_row(self) -> None:
        """Create the run's budget row. A row that already exists keeps the limits it was created with."""
        with self._engine.begin() as c:
            c.execute(
                text("INSERT INTO review_budgets(project_id,run_id,call_limit,token_limit) VALUES (:p,:r,:cl,:tl) "
                     "ON CONFLICT (project_id,run_id) DO NOTHING"),
                {**self._keys, "cl": self.call_limit, "tl": self.token_limit},
            )

    def _require_lease(self, c: Connection) -> None:
        """Refuse to seed the budget unless this attempt still holds the review's lease.

        A restore replaces the counters, so it must not run over an attempt that is still live. Two attempts
        of one review exist only after a lease expired, and a newer lease generation on a job that is still
        leased is what says so: the claim that took the lease away has it. The row lock taken here
        serialises the restore against that claim. A job that has finished, or that is leased under this
        same generation, has no live rival, so the account can be seeded from the durable rows.
        """
        job_id, generation = self._lease or (None, None)
        row = c.execute(text("SELECT state, lease_generation FROM jobs WHERE id=:id FOR UPDATE"),
                        {"id": job_id}).first()
        if row is not None and row.state == "leased" and row.lease_generation > generation:
            raise RuntimeError("another attempt of this review holds the lease: refusing to seed its budget")

    @property
    def remaining_tokens(self) -> int:
        with self._engine.begin() as c:
            left = c.execute(
                text("SELECT GREATEST(0, token_limit - charged_tokens) FROM review_budgets "
                     "WHERE project_id=:p AND run_id=:r"), self._keys).scalar_one_or_none()
        return int(left or 0)

    @property
    def stopped(self) -> bool:
        with self._engine.begin() as c:
            return bool(c.execute(
                text("SELECT stopped FROM review_budgets WHERE project_id=:p AND run_id=:r"), self._keys).scalar_one_or_none())

    @property
    def exhausted(self) -> bool:
        with self._engine.begin() as c:
            row = c.execute(
                text("SELECT stopped, calls >= call_limit AS at_call_limit FROM review_budgets "
                     "WHERE project_id=:p AND run_id=:r"), self._keys).one_or_none()
        return bool(row.stopped or row.at_call_limit) if row is not None else False

    @property
    def usage(self) -> BudgetUsage:
        with self._engine.begin() as c:
            row = c.execute(
                text("SELECT calls, charged_tokens, cost, costed_calls FROM review_budgets "
                     "WHERE project_id=:p AND run_id=:r"), self._keys).one()
        return BudgetUsage(int(row.calls), int(row.charged_tokens), row.cost if row.costed_calls else None)

    def stop(self) -> None:
        with self._engine.begin() as c:
            c.execute(text("UPDATE review_budgets SET stopped=true WHERE project_id=:p AND run_id=:r"), self._keys)

    def begin(self, request_id: UUID) -> bool:
        """Register the request, unless the same one is already in flight or completed in any process."""
        with self._engine.begin() as c:
            created = c.execute(
                text("INSERT INTO model_requests(project_id,run_id,attempt,request_id,state) "
                     "VALUES (:p,:r,:a,:q,'in_flight') "
                     "ON CONFLICT (project_id,run_id,attempt,request_id) WHERE state IN ('in_flight','completed') "
                     "DO NOTHING RETURNING id"),
                {**self._keys, "a": self._attempt, "q": request_id}).scalar_one_or_none()
        return created is not None

    def complete(self, request_id: UUID) -> None:
        with self._engine.begin() as c:
            c.execute(text("UPDATE model_requests SET state='completed' "
                           "WHERE project_id=:p AND run_id=:r AND attempt=:a AND request_id=:q AND state='in_flight'"),
                      {**self._keys, "a": self._attempt, "q": request_id})

    def fail(self, request_id: UUID) -> None:
        with self._engine.begin() as c:
            c.execute(text("UPDATE model_requests SET state='failed' "
                           "WHERE project_id=:p AND run_id=:r AND attempt=:a AND request_id=:q AND state='in_flight'"),
                      {**self._keys, "a": self._attempt, "q": request_id})

    def reopen(self, request_id: UUID) -> None:
        """Let a completed request be retried, for an answer its caller never received. The charge stays."""
        with self._engine.begin() as c:
            c.execute(text("UPDATE model_requests SET state='failed' "
                           "WHERE project_id=:p AND run_id=:r AND attempt=:a AND request_id=:q AND state='completed'"),
                      {**self._keys, "a": self._attempt, "q": request_id})

    def reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | None:
        result = self.try_reserve(tokens, request_id)
        return result if isinstance(result, Reservation) else None

    def try_reserve(self, tokens: int, request_id: UUID | None = None) -> Reservation | RefusalReason:
        """Spend one call slot and its token reservation in one statement, or refuse and say why.

        The request row is taken with ``FOR UPDATE`` before anything is charged, and it is held for the rest of the
        transaction. That is what makes one request worth at most one reservation: a second caller waits on that row
        and then reads it as reserved, instead of charging the budget and setting the same row open again. The
        ceiling is part of the same statement as the charge, so a reservation that cannot be recorded never moves
        the counters. A caller that reserves twice for one request without settling the first is breaking the
        contract ``begin`` exists to enforce, and is told so rather than being charged twice.
        """
        with self._engine.begin() as c:
            if request_id is None:
                # A caller with no logical request of its own (a direct charge, as the process-local budget
                # allows) still gets a row, so its reservation can be settled or given back by id. The id is
                # fresh, so it takes part in no duplicate guard.
                request_id = c.execute(
                    text("INSERT INTO model_requests(project_id,run_id,attempt,request_id,state) "
                         "VALUES (:p,:r,:a,gen_random_uuid(),'in_flight') RETURNING request_id"),
                    {**self._keys, "a": self._attempt}).scalar_one()
            held = c.execute(
                text("SELECT id, open FROM model_requests WHERE project_id=:p AND run_id=:r AND attempt=:a "
                     "AND request_id=:q AND state='in_flight' FOR UPDATE"),
                {**self._keys, "a": self._attempt, "q": request_id}).first()
            if held is not None and held.open:
                # One request is worth at most one live reservation, and the lock above is what makes that true. A
                # second caller is refused with its own reason rather than charged again, and rather than raising: the
                # retry the gateway makes after an outage that kept its reservation arrives here, and an exception
                # would leave that outage unanswered instead of returning its recorded fallback.
                return "already_reserved"
            if held is not None:
                charged = c.execute(
                    text("UPDATE review_budgets SET calls=calls+1, charged_tokens=charged_tokens+:t "
                         "WHERE project_id=:p AND run_id=:r AND NOT stopped AND calls < call_limit "
                         "AND charged_tokens + :t <= token_limit RETURNING id"),
                    {**self._keys, "t": tokens}).scalar_one_or_none()
                if charged is not None:
                    c.execute(text("UPDATE model_requests SET open=true, tokens=:t WHERE id=:i"),
                              {"i": held.id, "t": tokens})
                    return Reservation(tokens, held.id)
            state = c.execute(
                text("SELECT stopped, calls >= call_limit AS at_call_limit, "
                     "EXISTS (SELECT 1 FROM model_requests WHERE project_id=:p AND run_id=:r AND attempt=:a "
                     "AND request_id=:q AND state='in_flight') AS live "
                     "FROM review_budgets WHERE project_id=:p AND run_id=:r"),
                {**self._keys, "a": self._attempt, "q": request_id}).one()
        if not state.live:
            raise RuntimeError("a reservation needs a request that is in flight: call begin first")
        if state.stopped:
            return "stopped"
        return "call_limit" if state.at_call_limit else "token_limit"

    def release(self, reservation: Reservation) -> None:
        """Give back a reservation whose call the provider definitively did not serve. The call slot stays."""
        with self._engine.begin() as c:
            c.execute(
                text("WITH closed AS (UPDATE model_requests SET open=false WHERE id=:s AND project_id=:p "
                     "AND run_id=:r AND open RETURNING tokens) "
                     "UPDATE review_budgets SET charged_tokens = charged_tokens - (SELECT tokens FROM closed) "
                     "WHERE project_id=:p AND run_id=:r AND EXISTS (SELECT 1 FROM closed)"),
                {**self._keys, "s": reservation.serial})

    def abandon(self, reservation: Reservation) -> None:
        """Give back a reservation for an attempt that never reached the provider: tokens and the call slot."""
        with self._engine.begin() as c:
            c.execute(
                text("WITH closed AS (UPDATE model_requests SET open=false WHERE id=:s AND project_id=:p "
                     "AND run_id=:r AND open RETURNING tokens) "
                     "UPDATE review_budgets SET charged_tokens = charged_tokens - (SELECT tokens FROM closed), "
                     "calls = GREATEST(calls - 1, 0) "
                     "WHERE project_id=:p AND run_id=:r AND EXISTS (SELECT 1 FROM closed)"),
                {**self._keys, "s": reservation.serial})

    def settle(self, reservation: Reservation, reported: int, cost: Decimal | None = None) -> None:
        """Replace a reservation with the usage the provider reported, and stop the review on an overshoot."""
        with self._engine.begin() as c:
            c.execute(
                text("WITH closed AS (UPDATE model_requests SET open=false WHERE id=:s AND project_id=:p "
                     "AND run_id=:r AND open RETURNING tokens) "
                     "UPDATE review_budgets SET "
                     "charged_tokens = charged_tokens + :reported - (SELECT tokens FROM closed), "
                     "stopped = stopped OR (:reported > (SELECT tokens FROM closed)), "
                     "cost = CASE WHEN CAST(:cost AS NUMERIC) IS NULL THEN cost ELSE COALESCE(cost,0) + CAST(:cost AS NUMERIC) END, "
                     "costed_calls = costed_calls + CASE WHEN CAST(:cost AS NUMERIC) IS NULL THEN 0 ELSE 1 END "
                     "WHERE project_id=:p AND run_id=:r AND EXISTS (SELECT 1 FROM closed)"),
                {**self._keys, "s": reservation.serial, "reported": reported, "cost": cost})

    def restore(self, calls: int, charged_tokens: int, cost: Decimal | None = None, costed_calls: int = 0,
                stopped: bool = False) -> None:
        """Seed the row from what earlier attempts of this run durably spent.

        Unlike the process-local budget, this does not raise when the row already holds a spend: a second
        attempt of the same review shares the row. The counters are set to the account the caller passes,
        exactly as the process-local budget sets them, because that account is derived from the durable
        rows and is what keeps a crashed attempt's spend from being refunded or charged twice. A
        reservation an earlier attempt left open is closed in the same step, so it cannot be settled or
        released a second time.
        """
        if calls < 0 or charged_tokens < 0 or costed_calls < 0:
            raise ValueError("restored accounting cannot be negative")
        with self._engine.begin() as c:
            if self._lease is not None:
                self._require_lease(c)
            # The account this restore carries is the durable one: the usage rows plus what an agent row
            # says it spent, so it is set rather than merged. Merging would keep a reservation that an
            # attempt left open for a call whose row already exists, and charge the review for it twice.
            c.execute(
                text("UPDATE review_budgets SET calls=:calls, charged_tokens=:tokens, stopped = :stopped, "
                     "cost = CAST(:cost AS NUMERIC), costed_calls = :costed "
                     "WHERE project_id=:p AND run_id=:r"),
                {**self._keys, "calls": calls, "tokens": charged_tokens, "stopped": stopped,
                 "cost": cost, "costed": costed_calls})
            # A reservation an earlier attempt left open is closed here, before this attempt dispatches
            # anything: the call it was for is either in model_usage or presumed by the account above, and
            # a later settle or release of it must not move the counters a second time.
            c.execute(
                text("UPDATE model_requests SET open=false, "
                     "state = CASE WHEN state='in_flight' THEN 'failed' ELSE state END "
                     "WHERE project_id=:p AND run_id=:r AND attempt < :a AND open"),
                {**self._keys, "a": self._attempt})
