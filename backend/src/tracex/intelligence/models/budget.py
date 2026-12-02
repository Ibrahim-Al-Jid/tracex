"""Thread-safe accounting shared by the specialists of one review."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Literal
from uuid import UUID


@dataclass(frozen=True)
class BudgetUsage:
    requests: int
    charged_tokens: int


class ReviewBudget:
    def __init__(self, request_limit: int, token_limit: int) -> None:
        self.request_limit = request_limit
        self.token_limit = token_limit
        self._lock = Lock()
        self._requests = 0
        self._charged = 0
        self._stopped = False
        self._request_ids: set[UUID] = set()

    def reserve_preflight(self, request_id: UUID, *, remote: bool) -> Literal["reserved", "duplicate", "exhausted"]:
        with self._lock:
            if request_id in self._request_ids:
                return "duplicate"
            if self._stopped or len(self._request_ids) >= self.request_limit or self._requests >= self.request_limit:
                return "exhausted"
            self._request_ids.add(request_id)
            if remote:
                self._requests += 1
            return "reserved"

    def reserve(self, tokens: int) -> bool:
        with self._lock:
            if self._stopped or self._requests >= self.request_limit or self._charged + tokens > self.token_limit:
                return False
            self._requests += 1
            self._charged += tokens
            return True

    def settle(self, reserved: int, reported: int) -> None:
        with self._lock:
            self._charged += reported - reserved
            if reported > reserved:
                self._stopped = True

    @property
    def usage(self) -> BudgetUsage:
        with self._lock:
            return BudgetUsage(self._requests, self._charged)
