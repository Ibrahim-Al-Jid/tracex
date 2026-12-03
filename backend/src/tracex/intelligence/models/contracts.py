"""Provider-independent contracts for bounded text generation."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

VerificationStatus = Literal[
    "pending_verification", "verifying", "ready", "invalid", "revoked", "rate_limited", "unavailable",
    "timeout", "malformed_response", "model_not_available", "error",
]
VerificationErrorCode = Literal[
    "authentication_failed", "credential_expired", "credential_revoked", "rate_limited", "provider_unavailable", "verification_timeout",
    "malformed_response", "verification_failed", "credential_unavailable", "unsupported_provider",
    "model_not_available",
]

#: The codes that mean the model layer could not answer this request, so the static path has to stand:
#: the provider was unavailable, the provider timed out, the provider was still rate limiting, or the
#: request ran out of its own time before a provider call could be made.
OutageCode = Literal["unavailable", "timeout", "rate_limited", "deadline_exceeded"]
OUTAGE_CODES: frozenset[OutageCode] = frozenset({"unavailable", "timeout", "rate_limited", "deadline_exceeded"})

ErrorCode = Literal[
    "invalid", "credential_expired", "revoked", "rate_limited", "unavailable", "timeout", "malformed_response", "provider_error",
    "invalid_request", "budget_exceeded", "cancelled", "duplicate_request", "connection_not_ready", "model_not_available",
    "credential_unavailable", "deadline_exceeded",
]

VERIFICATION_MESSAGES: dict[VerificationStatus, str] = {
    "pending_verification": "Verify the current credential before use.",
    "verifying": "Verification is in progress.",
    "ready": "The provider connection is verified.",
    "invalid": "The provider rejected the credential. Check or replace the key.",
    "revoked": "Replace the revoked credential before verifying again.",
    "rate_limited": "The provider is limiting verification requests. Try again later.",
    "unavailable": "The connection could not be verified because a service is unavailable. Try again later.",
    "timeout": "Verification timed out. Try again.",
    "malformed_response": "The provider returned an invalid verification response.",
    "model_not_available": "The credential is valid but cannot use the configured model.",
    "error": "The provider connection could not be verified.",
}

def verification_message(status: VerificationStatus, code: VerificationErrorCode | None) -> str:
    if code == "credential_expired":
        return "The provider credential has expired. Replace it before verifying again."
    return VERIFICATION_MESSAGES[status]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class VerificationResult(Contract):
    provider: str
    status: VerificationStatus
    verified_at: datetime
    error_code: VerificationErrorCode | None
    message: str
    duration_ms: int = Field(ge=0)


class Message(Contract):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=2_097_152, repr=False)


class GenerationRequest(Contract):
    provider: str = Field(min_length=1, max_length=40)
    model: str | None = Field(default=None, min_length=1, max_length=200)
    messages: tuple[Message, ...] = Field(min_length=1, max_length=100, repr=False)
    temperature: float | None = Field(default=None, ge=0, le=1)
    max_output_tokens: int | None = Field(default=None, ge=16)
    timeout_seconds: float | None = Field(default=None, gt=0, le=120)
    metadata: dict[str, str] | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def validate_messages(self) -> Self:
        messages = self.messages[1:] if self.messages[0].role == "system" else self.messages
        if not messages or messages[0].role != "user" or any(message.role == "system" for message in messages):
            raise ValueError("Expected an optional leading system message followed by a user message.")
        return self


class Usage(Contract):
    input_tokens: int | None = Field(default=None, ge=0, strict=True)
    output_tokens: int | None = Field(default=None, ge=0, strict=True)
    total_tokens: int | None = Field(default=None, ge=0, strict=True)


class GatewayError(Contract):
    code: ErrorCode
    message: str
    retryable: bool = False


class StaticFallback(Contract):
    """What the model layer answers when the model is unusable: marked, reasoned and never empty.

    A review that receives this has no model judgment for the request, and the deterministic
    analysis stands on its own. ``message`` is the safe text a report can carry as is.
    """

    reason: OutageCode
    message: str = Field(min_length=1)
    degraded: Literal[True] = True
    # What the model layer knows deterministically about the request it could not judge.
    # Generation attempts dispatched, retries included; the input-token count is not one of them.
    model_calls: int = Field(ge=0)
    charged_tokens: int = Field(ge=0)


class GenerationResponse(Contract):
    provider: str
    model: str | None
    content: str | None = Field(default=None, repr=False)
    usage: Usage = Field(default_factory=Usage)
    status: Literal["completed", "error", "cancelled"]
    duration_seconds: float = Field(ge=0)
    error: GatewayError | None = None
    # Tokens this request charged the review, summed across its attempts, distinct from reported usage.
    charged_tokens: int = Field(default=0, ge=0)
    # Generation attempts this request dispatched, retries included. The input-token count is a metadata
    # request that spends no call slot, so it is not counted here either.
    model_calls: int = Field(default=0, ge=0)
    # Money, only when the model profile carries prices. None means "not priced", never "free".
    cost: Decimal | None = Field(default=None, ge=0)
    # Set only for an outage: the model was unusable, so this is the marked static answer instead.
    fallback: StaticFallback | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        """One total invariant: an outage always carries its fallback, and nothing else does.

        A caller can therefore read the fallback alone, or the status alone, and be right: an outage
        answer is `error` with a fallback, a completed answer has neither, and a fallback never reports
        numbers that differ from the response's own.
        """
        outage = self.error is not None and self.error.code in OUTAGE_CODES
        if outage and self.fallback is None:
            raise ValueError("An outage answer must carry its fallback.")
        if self.fallback is not None:
            if self.error is None or not outage or self.fallback.reason != self.error.code:
                raise ValueError("A fallback must answer the outage error it carries.")
            if (self.fallback.model_calls, self.fallback.charged_tokens) != (self.model_calls, self.charged_tokens):
                raise ValueError("A fallback must report the response's own call count and charge.")
        if (self.error is None) != (self.status == "completed"):
            raise ValueError("A completed answer carries no error, and an error is not a completed answer.")
        return self
