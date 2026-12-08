"""The only provider entry point for model connections and future review specialists."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from time import monotonic
from typing import Literal
from uuid import UUID

from tracex.core.errors import Unavailable, Unprocessable
from tracex.core.limits import Limits
from tracex.infrastructure.observability.logging import protect
from tracex.infrastructure.secrets.store import SecretStore, SecretStoreDenied, SecretStoreUnavailable
from tracex.intelligence.models.budget import Reservation, ReviewBudget
from tracex.intelligence.models.catalogue import discover
from tracex.intelligence.models.contracts import (
    ErrorCode,
    GatewayError,
    GenerationRequest,
    GenerationResponse,
    Usage,
    VerificationErrorCode,
    VerificationResult,
    VerificationStatus,
    verification_message,
)
from tracex.intelligence.models.outage import fallback, is_outage
from tracex.intelligence.models.providers import (
    AnthropicProvider,
    FakeProvider,
    GeminiProvider,
    OpenAIProvider,
    OpenRouterProvider,
    Provider,
    ProviderInput,
    ProviderOutput,
    definitive_response,
    error_for,
    normalize_error,
    retry_after,
)
from tracex.intelligence.models.selector import ModelProfile, ModelSelector, ProviderProfile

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


#: A usage row is written this many times before the review's budget is stopped.
USAGE_WRITE_ATTEMPTS = 3


class ReviewCancelled(Exception):
    pass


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


@dataclass(frozen=True)
class _Dispatch:
    """A logical request's answer, plus one usage record for each provider call it dispatched."""

    response: GenerationResponse
    attempts: list[ModelUsageRecord]


class ModelGateway:
    def __init__(self, selector: ModelSelector, secrets: SecretStore, limits: Limits, providers: Iterable[Provider], *,
                 verification_timeout: float = 10, is_current_ready: Callable[[ModelConnection], bool] | None = None,
                 usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> None:
        self.selector = selector
        self.secrets = secrets
        self.limits = limits
        self.verification_timeout = verification_timeout
        self.is_current_ready = is_current_ready
        self.usage_sink = usage_sink
        self.providers = {provider.id: provider for provider in providers}

    def profile(self, provider: str) -> ProviderProfile | None:
        return self.selector.profiles.get(provider) if provider in self.providers else None

    async def catalogue(self, connection: ModelConnection) -> dict[str, ModelProfile]:
        if connection.status != "ready":
            raise Unprocessable("Verify the model connection first.")
        profile = self.profile(connection.provider)
        if profile is None:
            return {}
        adapter = self.providers[connection.provider]
        try:
            async with asyncio.timeout(self.verification_timeout):
                key = await asyncio.to_thread(self.secrets.get, connection.secret_ref)
                with protect(key):
                    models = await discover(adapter, key, self.verification_timeout, next(iter(profile.models.values())))
        except Exception as exc:
            log.warning("Model catalogue lookup failed for %s: %s", connection.provider, type(exc).__name__)
            raise Unavailable("The provider model list could not be read. Check the connection and try again.") from None
        if models is None:
            return profile.models
        ordered = dict.fromkeys([*profile.models, *models])
        return {model: profile.models.get(model, models[model]) if not models[model].free else models[model]
                for model in ordered if model in models}

    def new_budget(self) -> ReviewBudget:
        return ReviewBudget(self.limits.model_calls_per_review, self.limits.total_tokens_per_review)

    async def verify(self, connection: ModelConnection) -> VerificationResult:
        # The key is protected in the log scrubber from the moment it is read until the check ends, so a value
        # that no pattern knows still cannot reach a log line through a provider's error text.
        with ExitStack() as guard:
            return await self._verify(connection, guard)

    async def _verify(self, connection: ModelConnection, guard: ExitStack) -> VerificationResult:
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
        except KeyError:
            # The secret is gone or cannot be read: permanent, the key has to be replaced (the same answer the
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
            log.warning("Credential read failed during verification: %s", type(exc).__name__)
            return result("unavailable")
        guard.enter_context(protect(key))

        adapter = self.providers[connection.provider]
        for attempt in range(3):
            try:
                await _run(lambda: adapter.verify(key, model, deadline - monotonic()), deadline, None)
            except Exception as exc:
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

    async def _current_ready(self, connection: ModelConnection, deadline: float, cancelled: asyncio.Event | None) -> bool:
        policy = self.is_current_ready
        return policy is None or await _run(lambda: asyncio.to_thread(policy, connection), deadline, cancelled)

    async def generate(self, connection: ModelConnection, request: GenerationRequest, budget: ReviewBudget,
                       request_id: UUID, cancelled: asyncio.Event | None = None,
                       usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> GenerationResponse:
        """Run one logical generation request and record its usage.

        The same ``request_id`` may be retried after a failed attempt; a duplicate of an in-flight or
        completed request is refused without touching the request's recorded state.

        ``usage_sink`` names the row the calls of this request belong to, for a caller that runs several agents in
        one process (the review worker): each agent's dispatch is recorded under its own ``agent_runs`` row, which
        is what a resumed attempt restores the budget from. It defaults to the sink the gateway was built with, so a
        caller that runs one request at a time keeps the old behaviour.
        """
        # The prompt, and below it the key, are protected in the log scrubber while the request is in flight.
        with ExitStack() as guard:
            guard.enter_context(protect(*(message.content for message in request.messages)))
            dispatched = await self._dispatch(connection, request, budget, request_id, cancelled, guard, usage_sink)
        try:
            await self._write_all(dispatched.attempts, budget, usage_sink)
        except asyncio.CancelledError:
            # The caller stopped waiting while the rows were being written. The writes still finish (they run
            # shielded), so the accounting is whole, but the caller will never see this answer. The call was
            # made and stays charged; only the duplicate guard is lifted, so the same id can be retried
            # instead of answering duplicate_request for an answer nobody received.
            budget.reopen(request_id)
            raise
        return dispatched.response

    async def _write_all(self, records: list[ModelUsageRecord], budget: ReviewBudget,
                         usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> None:
        """Write every record in one task that a cancellation of the caller cannot interrupt.

        A record that still cannot be written after its retries stops the review's budget: the call was made and
        charged, the durable accounting is short by one row, and the review must not dispatch again on numbers it
        cannot trust. The agent run's own usage (written with its outcome) still carries the call across a restart.
        """
        sink = usage_sink if usage_sink is not None else self.usage_sink
        if sink is None or not records:
            return

        async def run() -> None:
            for record in records:
                if not await self._write(record, sink):
                    budget.stop()

        await asyncio.shield(asyncio.ensure_future(run()))

    async def _write(self, record: ModelUsageRecord, sink: Callable[[ModelUsageRecord], None] | None) -> bool:
        """Write one record, retrying a transient fault. ``_write_all`` resolves the sink, once."""
        if sink is None:
            return True
        for attempt in range(USAGE_WRITE_ATTEMPTS):
            try:
                await asyncio.to_thread(sink, record)
                return True
            except Exception as exc:
                # The exception type is enough to tell a schema or permission fault from a transient one,
                # and nothing from the record itself (no prompt, no key) goes into the log.
                log.warning("Model usage could not be recorded for review accounting (attempt %d): %s",
                            attempt + 1, type(exc).__name__)
        return False

    async def _dispatch(self, connection: ModelConnection, request: GenerationRequest, budget: ReviewBudget,
                        request_id: UUID, cancelled: asyncio.Event | None, guard: ExitStack,
                        usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> _Dispatch:
        started = monotonic()
        model = request.model
        # What this logical request has cost the review, across every attempt it made.
        charged = 0
        attempts: list[ModelUsageRecord] = []

        def build(status: Literal["completed", "error", "cancelled"], error: GatewayError | None, *,
                  content: str | None = None, usage: Usage | None = None, cost: Decimal | None = None) -> GenerationResponse:
            """The one place an answer is built, so every answer satisfies the response contract.

            An outage always leaves with its marked static fallback, and the fallback reports the same
            call count and charge as the response, because both are taken from this dispatch here.
            """
            fields: dict[str, object] = {
                "provider": request.provider, "model": model, "status": status,
                "duration_seconds": monotonic() - started, "content": content, "usage": usage or Usage(),
                "error": error, "cost": cost, "charged_tokens": charged, "model_calls": len(attempts),
            }
            if error is not None and is_outage(error.code):
                fields["fallback"] = fallback(error.code, model_calls=len(attempts), charged_tokens=charged)
            return GenerationResponse.model_validate(fields)

        def answer(response: GenerationResponse) -> _Dispatch:
            return _Dispatch(build(response.status, response.error, content=response.content,
                                   usage=response.usage, cost=response.cost), attempts)

        def note(status: Literal["completed", "error", "cancelled"], error_code: str | None, usage: Usage,
                 attempt_charge: int, cost: Decimal | None, attempt_started: float) -> None:
            """Record one dispatched provider call, whether it answered, failed or was cancelled."""
            attempts.append(ModelUsageRecord(
                request_id=request_id, provider=request.provider, model=model, status=status, error_code=error_code,
                input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, charged_tokens=attempt_charge,
                cost=cost, duration_seconds=monotonic() - attempt_started,
            ))

        def refuse(code: ErrorCode) -> _Dispatch:
            """Answer without changing the request's recorded state (duplicates)."""
            return _Dispatch(build("cancelled" if code == "cancelled" else "error", error_for(code)), attempts)

        def failure(code: ErrorCode) -> _Dispatch:
            """Answer and let the same logical request be retried later."""
            budget.fail(request_id)
            return refuse(code)

        # The reservation of the attempt in flight. An escape that happens after the call went out and before
        # its row was noted still writes that row from the handler, so the rows keep adding up. These are
        # defined before the try because the handler reads them for an escape at any point, including a
        # cancellation during the credential read or the token count, before any reservation exists.
        pending: Reservation | None = None
        dispatched = False
        attempt_started = started
        # The outage code of the latest attempt that kept its reservation (408, 5xx, timeout, dropped connection),
        # and the tokens this dispatch has kept that way. Both belong to this dispatch only.
        kept_outage: ErrorCode | None = None
        kept_tokens = 0
        try:
            if not budget.begin(request_id):
                return refuse("duplicate_request")
            if cancelled is not None and cancelled.is_set():
                return failure("cancelled")
            if connection.status != "ready" or connection.provider != request.provider:
                return failure("connection_not_ready")
            adapter = self.providers.get(request.provider)
            if adapter is None:
                return failure("invalid_request")
            try:
                pinned = connection.selected_profile if request.model == connection.selected_model else None
                model, profile, output_limit, timeout, temperature = self.selector.select(request, pinned)
            except (KeyError, ValueError):
                return failure("invalid_request")
            minimum_reservation = output_limit + (profile.thinking_budget or 0)
            if budget.remaining_tokens < minimum_reservation:
                # No count request is worth making when the output cap alone no longer fits.
                return failure("budget_exceeded")

            deadline = started + timeout
            async def readiness() -> ErrorCode | None:
                """The code to answer with when the connection is not usable, or None when it is.

                The policy is application code and a local fault, so a failure in it is an answer, never an
                escape and never a provider outage. Every readiness check in this request answers the same way.
                """
                try:
                    ready = await self._current_ready(connection, deadline, cancelled)
                except ReviewCancelled:
                    return "cancelled"
                except TimeoutError:
                    return "deadline_exceeded" if monotonic() >= deadline else "connection_not_ready"
                except Exception as exc:
                    # A bug in the policy must not look like a deleted credential in the logs or the answer.
                    log.warning("The readiness policy failed and was answered as not ready: %s", type(exc).__name__)
                    return "connection_not_ready"
                return None if ready else "connection_not_ready"

            payload = ProviderInput(model, profile, request.messages, output_limit, temperature)
            code = await readiness()
            if code is not None:
                return failure(code)
            try:
                key = await _run(lambda: asyncio.to_thread(self.secrets.get, connection.secret_ref), deadline, cancelled)
            except ReviewCancelled:
                return failure("cancelled")
            except KeyError:
                # A missing or undecryptable secret is permanent: the key has to be replaced, and no provider
                # call was made for it, so it is definitive and never carries the degraded fallback.
                return failure("credential_unavailable")
            except TimeoutError:
                # The store did not answer in time. That is our own deadline if it has passed, and otherwise a
                # store outage, which is transient and so retryable, but still never a provider outage.
                return failure("deadline_exceeded" if monotonic() >= deadline else "secret_store_unavailable")
            except SecretStoreDenied:
                # A refused permission is permanent: no retry can grant it, and it is not an outage of the store.
                return failure("secret_store_denied")
            except Exception as exc:
                # A store outage is transient, so the request can be retried; it is not an outage code, so the
                # retries end as an error and never as the degraded static fallback. Nothing from the secret or
                # the store's own error is logged, only the exception type.
                log.warning("The provider credential could not be read: %s", type(exc).__name__)
                return failure("secret_store_unavailable")
            guard.enter_context(protect(key))

            # Counting input tokens is a metadata request: it never produces output and spends no call slot.
            if budget.exhausted:
                return failure("budget_exceeded")
            if adapter.remote_token_count:
                code = await readiness()
                if code is not None:
                    return failure(code)
            try:
                input_tokens = await _run(lambda: adapter.count_tokens(key, payload, deadline - monotonic()), deadline, cancelled)
                if type(input_tokens) is not int or input_tokens < 0:
                    return failure("malformed_response")
            except ReviewCancelled:
                return failure("cancelled")
            except TimeoutError:
                # A count that outlived the deadline is the deadline, not a provider timeout: the same rule the
                # secret read follows, so the caller can tell "we ran out of time" from "the provider was slow".
                return failure("deadline_exceeded" if monotonic() >= deadline else "timeout")
            except Exception as exc:
                return failure(normalize_error(exc).code)

            reserved = input_tokens + minimum_reservation
            for attempt in range(3):
                if cancelled is not None and cancelled.is_set():
                    return failure("cancelled")
                if monotonic() >= deadline:
                    return failure("deadline_exceeded")
                code = await readiness()
                if code is not None:
                    return failure(code)
                # Readiness is a real round trip, so the deadline or a cancel can land during it. That case is
                # caught after the reservation by the dispatched flag below, which gives the slot back; there is
                # deliberately no second check here, because one guard with a test is worth more than two.
                reservation = budget.try_reserve(reserved, request_id)
                if not isinstance(reservation, Reservation):
                    # Only the token limit can be the outage's doing: a stopped review and the call limit are real
                    # budget refusals. The second clause is a defensive check that is never false given how
                    # reservations work (every attempt of a dispatch reserves the same size, and no other call can
                    # hold more than the limit minus what this dispatch kept), so it cannot discriminate between
                    # cases; it only guards the rule if reservations ever differ in size.
                    if (reservation == "token_limit" and kept_outage is not None
                            and budget.remaining_tokens + kept_tokens >= reserved):
                        return failure(kept_outage)
                    return failure("budget_exceeded")
                pending = reservation
                attempt_started = monotonic()
                dispatched = False

                async def call() -> ProviderOutput:
                    nonlocal dispatched
                    dispatched = True
                    return await adapter.generate(key, payload, deadline - monotonic())

                try:
                    output = await _run(call, deadline, cancelled)
                except ReviewCancelled:
                    if not dispatched:
                        # The cancel arrived before the call went out: nothing was dispatched, nothing is charged
                        # and the call slot comes back with the tokens.
                        budget.abandon(reservation)
                        pending = None
                        return failure("cancelled")
                    charged += reservation.tokens
                    # The call was dispatched, so its reservation stays charged.
                    note("cancelled", "cancelled", Usage(), reservation.tokens, None, attempt_started)
                    pending = None
                    return failure("cancelled")
                except asyncio.CancelledError:
                    # Our caller stopped waiting: asyncio.wait_for, a task group or a shutdown. That is not a
                    # provider outcome, so it is not answered and continues to the caller. If the call never
                    # went out the slot and the tokens come back; if it did, the charge stays and its row is
                    # written by the handler at the end of this method before the cancellation continues.
                    if not dispatched:
                        budget.abandon(reservation)
                        pending = None
                        raise
                    charged += reservation.tokens
                    note("cancelled", "cancelled", Usage(), reservation.tokens, None, attempt_started)
                    pending = None
                    raise
                except Exception as exc:
                    if not dispatched:
                        # The deadline closed, or a cancel landed, before the call went out: no call was made,
                        # so the reservation and its call slot both come back.
                        budget.abandon(reservation)
                        pending = None
                        return failure("deadline_exceeded" if isinstance(exc, TimeoutError) else normalize_error(exc).code)
                    charged += reservation.tokens
                    error = normalize_error(exc)
                    attempt_charge = reservation.tokens
                    if definitive_response(exc):
                        # The provider answered with an error status, so the call did no work and is not billed.
                        budget.release(reservation)
                        charged -= reservation.tokens
                        attempt_charge = 0
                    note("error", error.code, Usage(), attempt_charge, None, attempt_started)
                    pending = None
                    if attempt_charge and is_outage(error.code):
                        # Only an attempt that keeps its reservation for an outage sets this; a released one leaves it.
                        kept_outage = error.code
                    kept_tokens += attempt_charge
                    if error.retryable and cancelled is not None and cancelled.is_set():
                        # A cancel that lands with a retryable failure decides the answer: the retry it would have
                        # stopped is never made, so the request ends cancelled rather than as an outage.
                        return failure("cancelled")
                    if not error.retryable or attempt == 2:
                        return failure(error.code)
                    delay = max(0.25 * 2 ** attempt, retry_after(exc))
                    if delay >= deadline - monotonic():
                        return failure(error.code)
                    try:
                        await _run(partial(asyncio.sleep, delay), deadline, cancelled)
                    except ReviewCancelled:
                        return failure("cancelled")
                    except TimeoutError:
                        return failure("deadline_exceeded")
                    continue
                charged += reservation.tokens
                response, attempt_charge = _complete(output, budget, reservation, started, request.provider, model, profile)
                charged += attempt_charge - reservation.tokens
                note(response.status, response.error.code if response.error is not None else None, response.usage,
                     attempt_charge, response.cost, attempt_started)
                pending = None
                if response.status == "completed":
                    budget.complete(request_id)
                else:
                    budget.fail(request_id)
                return answer(response)
            raise AssertionError("The final generation attempt must return.")
        except BaseException:
            # Nothing that escapes from here is a provider outcome, so it is not answered; it continues to
            # the caller. That covers an outer cancellation (asyncio.wait_for, a task group, shutdown) and
            # any unexpected fault after the request was registered. Either way the request must not stay
            # in flight, or a retry with its stable id would answer duplicate_request forever, and a call
            # that had already been dispatched keeps its charge and gets its row, so the rows still add up
            # to what the budget charged.
            if pending is not None:
                if dispatched:
                    # The call had gone out but died before its row was noted: a BaseException from the
                    # adapter, or a fault after the provider answered. Its charge and its slot stay, so its
                    # row is written here and the rows still add up to what the budget charged.
                    note("error", None, Usage(), pending.tokens, None, attempt_started)
                else:
                    # The escape landed after the reservation but before anything was dispatched, so nothing
                    # reached the provider: the slot and the tokens go back and no row is written.
                    budget.abandon(pending)
            budget.fail(request_id)
            await self._write_all(attempts, budget, usage_sink)
            raise


def _complete(output: ProviderOutput, budget: ReviewBudget, reservation: Reservation, started: float,
              provider: str, model: str, profile: ModelProfile) -> tuple[GenerationResponse, int]:
    """Reconcile one answered call against its reservation; returns the answer and what it charged.

    This is the only place a GenerationResponse is built outside ``build()``, because the charge it settles
    depends on the provider's own usage and must be reconciled before the response exists. ``build()`` then
    revalidates it against the same contract, so it cannot leave as an answer that breaks the invariants.
    """
    error: GatewayError | None = None
    try:
        usage, content, total, cost = _reported(output, profile)
    except Exception as exc:
        # An adapter that hands back something that is not a ProviderOutput is our own fault, not the
        # provider's, but the call went out and may have been billed, so the reservation stays charged and
        # the row and the answer are written as a malformed response. The type is logged, nothing else.
        log.warning("A provider adapter returned an unusable output: %s", type(exc).__name__)
        return GenerationResponse(provider=provider, model=model, duration_seconds=monotonic() - started,
                                  status="error", usage=Usage(), error=error_for("malformed_response"),
                                  charged_tokens=reservation.tokens), reservation.tokens
    charged = reservation.tokens
    if total is not None:
        budget.settle(reservation, total, cost)
        charged = total
        if total > reservation.tokens:
            error = error_for("budget_exceeded")
    if error is None and content is None:
        error = error_for("malformed_response")
    return GenerationResponse(provider=provider, model=model, duration_seconds=monotonic() - started,
                              status="completed" if error is None else "error", content=content if error is None else None,
                              usage=usage, error=error, charged_tokens=charged, cost=cost), charged


def _reported(output: ProviderOutput, profile: ModelProfile) -> tuple[Usage, str | None, int | None, Decimal | None]:
    """Read an adapter's output into usage, content, the total to settle and the cost, validating its shape.

    ``total`` is None when the usage is unknown, and then the reservation stays charged. Usage that reports
    zero tokens, with or without an answer, is unknown, not free: a proxy or adapter that drops the usage
    block would otherwise refund the whole reservation and bypass the review's token cap.
    """
    usage = output.usage
    if not isinstance(usage, Usage):
        raise TypeError("usage")
    content = output.content if isinstance(output.content, str) and output.content.strip() else None
    total = usage.total_tokens
    if usage.input_tokens is not None and usage.output_tokens is not None:
        total = max(total or 0, usage.input_tokens + usage.output_tokens)
        if usage.total_tokens is None:
            usage = usage.model_copy(update={"total_tokens": total})
    if total == 0:
        return usage, content, None, None
    return usage, content, total, profile.cost_for(usage.input_tokens, usage.output_tokens)


async def _run[T](operation: Callable[[], Awaitable[T]], deadline: float, cancelled: asyncio.Event | None) -> T:
    if cancelled is not None and cancelled.is_set():
        raise ReviewCancelled
    async with asyncio.timeout_at(asyncio.get_running_loop().time() + max(0.0, deadline - monotonic())):
        if deadline <= monotonic():
            raise TimeoutError
        if cancelled is None:
            return await operation()

        async def execute() -> T:
            return await operation()

        call = asyncio.create_task(execute())
        stop = asyncio.create_task(cancelled.wait())
        try:
            await asyncio.wait((call, stop), return_when=asyncio.FIRST_COMPLETED)
            if call.done() and not call.cancelled():
                # The call finished in the same tick the cancel arrived: settle the answer it produced
                # instead of discarding work the provider did and billed for.
                return call.result()
            if cancelled.is_set():
                raise ReviewCancelled
            return call.result()
        finally:
            call.cancel()
            stop.cancel()
            await asyncio.gather(call, stop, return_exceptions=True)


def create_gateway(selector: ModelSelector, secrets: SecretStore, limits: Limits, *, development: bool,
                   openrouter_requires_zdr: bool = True,
                   verification_timeout: float = 10,
                   is_current_ready: Callable[[ModelConnection], bool] | None = None,
                   usage_sink: Callable[[ModelUsageRecord], None] | None = None) -> ModelGateway:
    """Every wired gateway requires zero-data retention from OpenRouter unless it is told otherwise.

    ``openrouter_requires_zdr`` exists for one caller only, the development-only test path the real-model journey
    needs, and defaults to on so a gateway built without thinking about it keeps the shipped policy.
    """
    providers: list[Provider] = [OpenAIProvider(), AnthropicProvider(), GeminiProvider(),
                                 OpenRouterProvider(require_zero_data_retention=openrouter_requires_zdr)]
    if development:
        providers.append(FakeProvider())
    return ModelGateway(selector, secrets, limits, providers, verification_timeout=verification_timeout,
                        is_current_ready=is_current_ready, usage_sink=usage_sink)
