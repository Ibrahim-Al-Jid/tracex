"""Connection verification: the one call that proves a stored key still works.

Verification has its own reason to change: it reads a key out of the store, asks the provider one question about it, and
turns whatever comes back into the vocabulary the connection row records. Dispatch, retry and reconciliation stay in
gateway.py, and the two meet through ``ModelGateway``, which inherits this mixin, so ``gateway.verify`` is still the call
every caller makes.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import partial
from time import monotonic
from typing import TYPE_CHECKING

from tracex.agents.models.providers import Provider, normalize_error, retry_after
from tracex.core.model_connections import (
    VerificationErrorCode,
    VerificationResult,
    VerificationStatus,
    verification_message,
)
from tracex.core.model_contracts import ErrorCode
from tracex.infrastructure.observability.logging import protect
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreDenied, SecretStoreUnavailable, SecretStoreUnreadable

if TYPE_CHECKING:
    from tracex.agents.models.selector import ProviderProfile
    from tracex.core.model_connections import ModelConnection

log = logging.getLogger(__name__)

VERIFICATION_FAILURES: dict[ErrorCode, tuple[VerificationStatus, VerificationErrorCode]] = {
    "invalid": ("invalid", "authentication_failed"),
    "credential_expired": ("invalid", "credential_expired"),
    "revoked": ("revoked", "credential_revoked"),
    "rate_limited": ("rate_limited", "rate_limited"),
    "unavailable": ("unavailable", "provider_unavailable"),
    "timeout": ("timeout", "verification_timeout"),
    "malformed_response": ("malformed_response", "malformed_response"),
    "model_not_available": ("model_not_available", "model_not_available"),
}


class ConnectionVerification:
    """Verification as a mixin: it states what it reads off the gateway it is mixed into, and owns nothing else."""

    secrets: SecretStore
    verification_timeout: float
    providers: dict[str, Provider]
    profile: Callable[[str], ProviderProfile | None]

    async def verify(self, connection: ModelConnection) -> VerificationResult:
        # The key is protected in the log scrubber from the moment it is read until the check ends, so a value
        # that no pattern knows still cannot reach a log line through a provider's error text.
        with ExitStack() as guard:
            return await self._verify(connection, guard)

    async def _verify(self, connection: ModelConnection, guard: ExitStack) -> VerificationResult:
        from tracex.agents.models.gateway import _run  # noqa: PLC0415 - the helper lives with dispatch, which this
        # module cannot import at module level without closing the cycle back through the mixin.
        started = monotonic()

        def result(status: VerificationStatus, code: VerificationErrorCode | None = None) -> VerificationResult:
            return VerificationResult(
                provider=connection.provider, status=status, verified_at=datetime.now(UTC), error_code=code,
                message=verification_message(status, code), duration_ms=int((monotonic() - started) * 1000),
            )

        if connection.status == "revoked":
            return result("revoked", "credential_revoked")
        profile = self.profile(connection.provider)
        if profile is None:
            return result("error", "unsupported_provider")
        model, settings = next(iter(profile.models.items()))
        deadline = started + min(self.verification_timeout, settings.timeout_seconds)
        try:
            key = await _run(lambda: asyncio.to_thread(self.secrets.get, connection.secret_ref), deadline, None)
        except TimeoutError:
            return result("timeout", "verification_timeout")
        except SecretStoreUnreadable:
            # The secret is gone, cannot be read, or the reference was never one: permanent, the key has to be replaced (the same answer the
            # generation path gives), so the code says so and the message does not promise a retry will help.
            return result("unavailable", "credential_unavailable")
        except SecretStoreDenied:
            # The store refused the deployment's own permission: permanent, nothing wrong with the key, and no retry
            # can grant access, so it is not the store-outage answer and never carries the key's fault.
            return result("error", "secret_store_denied")
        except (OSError, SecretStoreUnavailable):
            # The store did not answer: transient, and nothing is wrong with the key, so it carries no key fault.
            return result("unavailable")
        except Exception as exc:
            # Everything above covers the store's own answers. What is left came from reading the store too: no
            # request reached the provider and nothing has shown the key to be wrong, so verification_failed would
            # claim a verification that never ran and send the user to replace a key that may be fine. The retry
            # answer is the true one, and the adapter's own failures below are what verification_failed is for.
            #
            # ERR-42 records this as its one deliberate exception: the ruling is that a failure nothing classified is
            # a permanent internal error, and this branch cannot say that, because the only permanent answer the
            # verification body has is "error" with verification_failed, which would claim a verification that never
            # ran. Changing the status here would be a change to what callers see, which the item's scope rules out.
            # The follow-up is a decision on adding that answer to the verification body.
            log.warning("Credential read failed during verification: %s", type(exc).__name__)
            return result("unavailable")
        guard.enter_context(protect(key))

        adapter = self.providers[connection.provider]
        for attempt in range(3):
            try:
                await _run(lambda: adapter.verify(key, model, deadline - monotonic()), deadline, None)
            except Exception as exc:  # normalized to a status and code, retried only while that status is rate_limited or unavailable
                error = normalize_error(exc)
                status, code = VERIFICATION_FAILURES.get(error.code, ("error", "verification_failed"))
                if status not in {"rate_limited", "unavailable"} or attempt == 2:
                    return result(status, code)
                delay = max(0.25 * 2 ** attempt, retry_after(exc))
                if delay >= deadline - monotonic():
                    return result(status, code)
                try:
                    await _run(partial(asyncio.sleep, delay), deadline, None)
                except TimeoutError:
                    return result("timeout", "verification_timeout")
            else:
                return result("ready")
        raise AssertionError("The final verification attempt must return.")
