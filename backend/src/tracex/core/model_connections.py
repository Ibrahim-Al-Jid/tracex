"""What a model connection is, and what a call against one records: the shapes this module stores.

They live in core because three layers need them and none may import the other two: the feature package that stores the
rows (``modules/model_connections``), the gateway that dispatches on one, and the connection routes that read them back.
Core is a leaf, so a shape here adds no edge in either direction - the same reason the request and the answer of a call
live in ``core.model_contracts``.

Nothing here reads a secret or a row: ``ModelConnection.secret_ref`` is a reference the gateway resolves at dispatch,
which is what lets a selection be logged, stored and asserted on without the key being anywhere near it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from tracex.core.contract import Contract
from tracex.core.model_contracts import ModelProfile


@dataclass(frozen=True)
class ModelConnection:
    """An account-scoped connection read by trusted application code."""

    provider: str
    secret_ref: str = field(repr=False)
    status: str
    id: UUID | None = None
    account_id: UUID | None = None
    selected_model: str | None = None
    selected_profile: ModelProfile | None = None


@dataclass(frozen=True)
class ModelUsageRecord:
    """One dispatched provider call in the shape the model_usage table stores: tokens and cost, never prompts.

    A logical request that retried writes one record per dispatched attempt, so the records of a review
    sum to the tokens the budget charged and their count equals the calls the budget counted.
    """

    request_id: UUID
    provider: str
    model: str | None
    status: Literal["completed", "error", "cancelled"]
    error_code: str | None
    input_tokens: int | None
    output_tokens: int | None
    charged_tokens: int
    cost: Decimal | None
    duration_seconds: float


VerificationStatus = Literal[
    "pending_verification", "verifying", "ready", "invalid", "revoked", "rate_limited", "unavailable",
    "timeout", "malformed_response", "model_not_available", "error",
]
VerificationErrorCode = Literal[
    "authentication_failed", "credential_expired", "credential_revoked", "rate_limited", "provider_unavailable", "verification_timeout",
    "malformed_response", "verification_failed", "credential_unavailable", "secret_store_denied",
    "unsupported_provider", "model_not_available",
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
    if code == "credential_unavailable":
        return "The stored credential could not be read. Replace the key before verifying again."
    if code == "secret_store_denied":
        return "The credential store refused the deployment's access. Fix the store permission before verifying again."
    return VERIFICATION_MESSAGES[status]


class VerificationResult(Contract):
    provider: str
    status: VerificationStatus
    verified_at: datetime
    error_code: VerificationErrorCode | None
    message: str
    duration_ms: int = Field(ge=0)
