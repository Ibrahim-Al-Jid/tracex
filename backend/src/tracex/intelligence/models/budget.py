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
from typing import Literal
from uuid import UUID

RequestState = Literal["in_flight", "completed", "failed"]
RefusalReason = Literal["stopped", "call_limit", "token_limit"]


@dataclass(frozen=True)
class BudgetUsage:
    calls: int
    charged_tokens: int
    cost: Decimal | None


@dataclass(frozen=True)
class Reservation:
    """A charged token reservation for one dispatched call.

    ``serial`` identifies the reservation within its budget, so a second ``release`` or ``abandon``
    of the same reservation cannot return a slot or tokens that another in-flight call holds.
    """

    tokens: int
    serial: int = 0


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

    def reserve(self, tokens: int) -> Reservation | None:
        """Charge one call slot and its token reservation, or refuse when a ceiling is reached."""
        result = self.try_reserve(tokens)
        return result if isinstance(result, Reservation) else None

    def try_reserve(self, tokens: int) -> Reservation | RefusalReason:
        """Like ``reserve``, but a refusal says why: the review was stopped, the call limit or the token limit."""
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
