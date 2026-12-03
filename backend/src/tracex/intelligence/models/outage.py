"""D4: what the model layer answers when the model is unusable.

The plan's line for D4 is "bounded retry, static fallback, a safe error, and no background retry
after a cancel". The gateway owns the first, third and fourth inside one request: it retries at most
three times, never past the request deadline, always answers with a typed safe error, and abandons
everything when the caller cancels. This module owns the second.

An outage is a request the model layer could not answer: the provider was unavailable, the provider
timed out, the provider was still rate limiting when the request had nowhere left to wait (the retries
ran out, the pause would have run past the deadline, or the input-token count itself was refused), or
the request ran out of its own time before a provider call could be made. A rate limit answered on an
early attempt is retried, not reported as an outage.

Everything else the gateway can answer is not an outage: a rejected key, a model the key cannot use, a
malformed response, a bad request, an exhausted budget or a refused duplicate are all definitive
answers, and pretending they were an outage would hide a real fault. The one exception is a budget that
this request drained itself: when the reservations it kept for its own outage (a timeout, a 408 or a 5xx)
are what stops its next attempt from fitting, it ends as that outage and the fallback runs.

For an outage the model layer still answers: `StaticFallback` carries the reason, a safe message a
report can print as it is, and the two facts the layer knows for certain, how many provider calls the
request made and what it charged the review. It is marked `degraded`, so a caller cannot mistake it
for model judgment. Wiring it into the review worker, and producing the deterministic findings it
refers to, are R1.5 and the source pipeline's work, not this layer's.
"""

from __future__ import annotations

from typing import TypeGuard

from tracex.intelligence.models.contracts import OUTAGE_CODES, ErrorCode, GenerationResponse, OutageCode, StaticFallback
from tracex.intelligence.models.providers import error_for


def is_outage(code: ErrorCode | None) -> TypeGuard[OutageCode]:
    return code in OUTAGE_CODES


def fallback(code: OutageCode, *, model_calls: int, charged_tokens: int) -> StaticFallback:
    """The marked static answer for one outage code."""
    # The message is the fixed one for the code, never whatever an error happened to carry.
    return StaticFallback(reason=code, message=error_for(code).message, model_calls=model_calls,
                          charged_tokens=charged_tokens)


def fallback_for(response: GenerationResponse) -> StaticFallback | None:
    """The marked static answer for an outage response, or None when the answer stands on its own."""
    code = response.error.code if response.error is not None else None
    if not is_outage(code):
        return None
    return fallback(code, model_calls=response.model_calls, charged_tokens=response.charged_tokens)
