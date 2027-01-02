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

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from tracex.seam import (
    BudgetUsage,
    RefusalReason,
    RequestState,
    Reservation,
    ReviewBudget,
)

#: The names this module used to define and now re-exports from the seam, so every existing importer
#: keeps them.
__all__ = [
    "BudgetUsage",
    "RefusalReason",
    "RequestState",
    "Reservation",
    "ReviewBudget",
]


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

    def _owns_lease(self, c: Connection, *, allow_finished: bool = False) -> bool:
        """Serialize a short accounting transaction against a reclaim, never against the provider call."""
        if self._lease is None:
            return True
        job_id, generation = self._lease
        row = c.execute(text("SELECT state, lease_generation FROM jobs WHERE id=:id AND project_id=:p "
                             "AND run_id=:r FOR UPDATE"), {**self._keys, "id": job_id}).first()
        if row is None:
            return True
        if row.state != "leased":
            # Nobody holds the lease, so no rival is live: the generation that ended it is history. Comparing it
            # anyway refused to seed the account of a review whose job had simply finished, which is the state a
            # restart finds its predecessor in.
            return allow_finished
        return bool(row.lease_generation == generation)

    def _require_lease(self, c: Connection) -> None:
        if not self._owns_lease(c, allow_finished=True):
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
            if not self._owns_lease(c):
                return
            c.execute(text("UPDATE review_budgets SET stopped=true WHERE project_id=:p AND run_id=:r"), self._keys)

    def begin(self, request_id: UUID) -> bool:
        """Register the request, unless the same one is already in flight or completed in any process."""
        with self._engine.begin() as c:
            if not self._owns_lease(c):
                return False
            created = c.execute(
                text("INSERT INTO model_requests(project_id,run_id,attempt,request_id,state) "
                     "VALUES (:p,:r,:a,:q,'in_flight') "
                     "ON CONFLICT (project_id,run_id,attempt,request_id) WHERE state IN ('in_flight','completed') "
                     "DO NOTHING RETURNING id"),
                {**self._keys, "a": self._attempt, "q": request_id}).scalar_one_or_none()
        return created is not None

    def complete(self, request_id: UUID) -> None:
        with self._engine.begin() as c:
            if not self._owns_lease(c):
                return
            c.execute(text("UPDATE model_requests SET state='completed' "
                           "WHERE project_id=:p AND run_id=:r AND attempt=:a AND request_id=:q AND state='in_flight'"),
                      {**self._keys, "a": self._attempt, "q": request_id})

    def fail(self, request_id: UUID) -> None:
        with self._engine.begin() as c:
            if not self._owns_lease(c):
                return
            c.execute(text("UPDATE model_requests SET state='failed' "
                           "WHERE project_id=:p AND run_id=:r AND attempt=:a AND request_id=:q AND state='in_flight'"),
                      {**self._keys, "a": self._attempt, "q": request_id})

    def reopen(self, request_id: UUID) -> None:
        """Let a completed request be retried, for an answer its caller never received. The charge stays."""
        with self._engine.begin() as c:
            if not self._owns_lease(c):
                return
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
            if not self._owns_lease(c):
                return "stopped"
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
                    # A retry can use the same logical request after a definitive rejection. Give each
                    # reservation a fresh handle, so a late release of the first cannot settle its retry.
                    serial = c.execute(text("UPDATE model_requests SET id=gen_random_uuid(), open=true, tokens=:t "
                                            "WHERE id=:i RETURNING id"), {"i": held.id, "t": tokens}).scalar_one()
                    return Reservation(tokens, serial)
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
            if not self._owns_lease(c):
                return
            c.execute(
                text("WITH closed AS (UPDATE model_requests SET open=false WHERE id=:s AND project_id=:p "
                     "AND run_id=:r AND open RETURNING tokens) "
                     "UPDATE review_budgets SET charged_tokens = charged_tokens - (SELECT tokens FROM closed) "
                     "WHERE project_id=:p AND run_id=:r AND EXISTS (SELECT 1 FROM closed)"),
                {**self._keys, "s": reservation.serial})

    def abandon(self, reservation: Reservation) -> None:
        """Give back a reservation for an attempt that never reached the provider: tokens and the call slot."""
        with self._engine.begin() as c:
            if not self._owns_lease(c):
                return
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
            if not self._owns_lease(c):
                return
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

    def _retire_reservations(self, c: Connection) -> None:
        # The old generation can no longer report an outcome. Its charges stay as they were at the crash.
        c.execute(
            text("UPDATE model_requests SET open=false, "
                 "state = CASE WHEN state='in_flight' THEN 'failed' ELSE state END "
                 "WHERE project_id=:p AND run_id=:r AND attempt < :a AND (open OR state='in_flight')"),
            {**self._keys, "a": self._attempt})

    def unreserved_dispatches(self) -> int:
        """How many calls an earlier attempt dispatched and left with no usage row.

        Each of these is charged by the ledger already, at the reservation it made, so it must not be presumed
        again. A call the ledger never saw has no row here, which is the case the presumption is for.
        """
        with self._engine.begin() as c:
            return int(c.execute(
                text("SELECT count(*) FROM model_requests q WHERE q.project_id=:p AND q.run_id=:r "
                     "AND q.attempt < :a AND NOT EXISTS (SELECT 1 FROM model_usage u WHERE u.project_id=:p "
                     "AND u.run_id=:r AND u.request_id = q.request_id::text)"),
                {**self._keys, "a": self._attempt}).scalar_one())

    def presume(self, calls: int, tokens: int) -> None:
        """Add a charge the ledger does not carry: a call that went out before the worker died.

        Added, never assigned: the row already holds what the ledger charged, and this is the part the ledger
        could not see.
        """
        if calls < 0 or tokens < 0:
            raise ValueError("a presumed charge cannot be negative")
        if not calls and not tokens:
            return
        with self._engine.begin() as c:
            self._require_lease(c)
            c.execute(
                text("UPDATE review_budgets SET calls = calls + :calls, charged_tokens = charged_tokens + :tokens "
                     "WHERE project_id=:p AND run_id=:r"),
                {**self._keys, "calls": calls, "tokens": tokens})

    def resume_dispatches(self) -> bool:
        """Keep the account that was charged in the same transaction as each reservation.

        The usage sink runs later, after a possible retry. Replacing the counters with its partial
        observations can refund a repair call or a provider retry. Adding usage to the reservations
        charges the same work twice. Only runs without a request ledger need the historical fallback.
        """
        with self._engine.begin() as c:
            self._require_lease(c)
            recorded = c.execute(
                text("SELECT EXISTS (SELECT 1 FROM model_requests WHERE project_id=:p AND run_id=:r)"),
                self._keys).scalar_one()
            if recorded:
                self._retire_reservations(c)
            return bool(recorded)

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
            self._retire_reservations(c)
