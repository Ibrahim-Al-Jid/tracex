"""D4: what the model layer answers when the model is unusable.

The plan's line for D4 is "bounded retry, static fallback, a safe error, and no background retry
after a cancel". The gateway owns the first, third and fourth inside one request: it retries at most
three times, never past the request deadline, always answers with a typed safe error, and abandons
everything when the caller cancels. This module owns the second.

An outage is a provider that cannot serve the request now: unavailable, a timeout, or a rate limit the
provider is still applying when the request has nowhere left to wait (the retries ran out, the pause
would have run past the deadline, or the input-token count itself was refused). A rate limit answered
on an early attempt is retried, not reported as an outage. Everything else the gateway can answer is
not an outage. A rejected key,
a model the key cannot use, a malformed response, a bad request, an exhausted budget or a refused
duplicate are all definitive answers, and pretending they were an outage would hide a real fault.

For an outage the model layer still answers: `StaticFallback` carries the reason, a safe message a
report can print as it is, and the two facts the layer knows for certain, how many provider calls the
request made and what it charged the review. It is marked `degraded`, so a caller cannot mistake it
for model judgment. Wiring it into the review worker, and producing the deterministic findings it
refers to, are R1.5 and the source pipeline's work, not this layer's.
"""

from __future__ import annotations

from typing import TypeGuard

from tracex.intelligence.models.contracts import ErrorCode, GenerationResponse, OutageCode, StaticFallback
from tracex.intelligence.models.providers import error_for

#: The provider could not serve the request now, so the deterministic path has to stand.
OUTAGE_CODES: frozenset[OutageCode] = frozenset({"unavailable", "timeout", "rate_limited"})


def is_outage(code: ErrorCode | None) -> TypeGuard[OutageCode]:
    return code in OUTAGE_CODES


def fallback_for(response: GenerationResponse) -> StaticFallback | None:
    """The marked static answer for an outage response, or None when the answer stands on its own."""
    code = response.error.code if response.error is not None else None
    if not is_outage(code):
        return None
    return StaticFallback(
        # The message is the fixed one for the code, never whatever the error happened to carry.
        reason=code, message=error_for(code).message, model_calls=response.model_calls,
        charged_tokens=response.charged_tokens,
    )
