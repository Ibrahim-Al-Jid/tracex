"""The verification half of the model contracts: a credential check and its fixed messages.

The request and the answer of a generation call moved to :mod:`tracex.core.model_contracts` in phase 4,
because the engine and a feature module both read them and neither may import the model layer. What is left
is what only this package and the connection routes ask about: whether a stored credential works.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from tracex.core.contract import Contract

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
