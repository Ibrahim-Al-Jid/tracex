"""What each store failure is answered with at the generation path, proved at the store boundary.

The failure is made where it is meant to happen: the secret store's own read raises, so the gateway sees a store that
could not be reached rather than a provider that answered badly. A provider error standing in for a store outage is what
this file replaces.

Scope note, so nothing here is read as more than it proves: the AWS adapter still converts an unexpected exception from
the SDK into SecretStoreUnavailable, so through that adapter an unclassified failure never reaches the gateway as itself.
These tests prove the port boundary, which is where the policy is written, and the adapter's own catch is recorded in the
pull request as the remaining gap.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from tests.test_model_gateway import CANARY, CONNECTION, gateway, request

from tracex.agents.models.budget import ReviewBudget
from tracex.infrastructure.secrets.store import SecretStoreUnavailable, UnclassifiedStoreFault


def _gateway_with_store_failure(error: BaseException):  # noqa: ANN202
    model_gateway, adapter = gateway(generate=AsyncMock())
    secrets = Mock()
    secrets.get.side_effect = error
    model_gateway.secrets = secrets
    return model_gateway, adapter


def _generate(model_gateway) -> object:  # noqa: ANN001
    return asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4()))


def test_a_store_that_cannot_be_reached_is_retryable_and_never_the_fallback() -> None:
    """A real store outage, raised by the store's own read: retryable, and never the degraded static path."""
    model_gateway, adapter = _gateway_with_store_failure(ConnectionError("the store could not be reached"))
    result = _generate(model_gateway)
    assert result.error.code == "secret_store_unavailable"
    assert result.error.retryable is True
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


def test_the_ports_own_outage_answer_is_the_same_answer() -> None:
    model_gateway, adapter = _gateway_with_store_failure(SecretStoreUnavailable())
    result = _generate(model_gateway)
    assert result.error.code == "secret_store_unavailable"
    assert result.error.retryable is True
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


def test_a_failure_nothing_classified_is_raised_as_the_internal_fault_and_never_answered_as_an_outage() -> None:
    """The ruling: a failure nothing classified is ours, so it is not answered as an outage to wait out.

    It leaves the gateway as the internal fault the task-level branch answers, which is the only place in the tree that
    can say "this task could not complete because of an internal error" without inventing a public code.
    """
    model_gateway, adapter = _gateway_with_store_failure(RuntimeError(CANARY))
    with pytest.raises(UnclassifiedStoreFault) as raised:
        _generate(model_gateway)
    assert CANARY not in str(raised.value)  # the fault carries no text from the store
    adapter.generate.assert_not_awaited()


def test_a_permission_error_is_a_denial_and_neither_an_outage_nor_our_bug() -> None:
    """A blanket OSError catch would call this transient. It is permanent, it is the deployment's, and it has its own
    answer: the denial, which tells an operator what to fix. It is not our bug and must not read as one."""
    model_gateway, adapter = _gateway_with_store_failure(PermissionError("the store's directory is not readable"))
    result = _generate(model_gateway)
    assert result.error.code == "secret_store_denied"
    assert result.error.retryable is False
    assert result.error.message == "The credential store refused the deployment's access. Fix the store permission."
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


def test_a_store_read_is_actually_retried_and_the_second_read_is_the_answer() -> None:
    """The retry proof, made at the store: the first read fails as an outage, the caller retries, the second succeeds.

    The baseline has no retry loop around a store read. The gateway answers the outage with the retryable code and its
    fixed advice, "The credential store did not answer. Try again later.", and the retry is the caller's. This proves that
    path end to end: the first call answers the retryable outage with no fallback and no provider call, the second call
    reads the store again and completes. No retry loop was added to make it pass.
    """
    model_gateway, adapter = gateway()
    secrets = Mock()
    secrets.get.side_effect = [ConnectionError("the store could not be reached"), "sk-live-value"]
    model_gateway.secrets = secrets

    first = _generate(model_gateway)
    assert first.error.code == "secret_store_unavailable"
    assert first.error.message == "The credential store did not answer. Try again later."
    assert first.error.retryable is True and first.fallback is None
    assert adapter.generate.await_count == 0  # nothing reached the provider on the failed read

    second = _generate(model_gateway)
    assert second.error is None and second.status == "completed"
    assert second.fallback is None
    assert secrets.get.call_count == 2
    assert adapter.generate.await_count == 1


def test_a_provider_outage_is_still_retried_and_still_never_falls_back() -> None:
    """A provider outage, named as one: the retry policy is unchanged and the answer is never the static fallback."""
    from tests.test_model_gateway import response_error

    model_gateway, adapter = gateway(generate=AsyncMock(side_effect=[response_error(503), response_error(503)]))
    result = _generate(model_gateway)
    assert adapter.generate.await_count == 3
    assert result.status == "error"
    assert result.fallback is None


# ---- the adapter's own classification, grounded in botocore 1.44.17 -------------------------------------------------

def _aws_store(error: BaseException):
    from tracex.infrastructure.secrets.aws import AwsSecretStore

    client = Mock()
    client.get_secret_value.side_effect = error
    return AwsSecretStore("eu-west-1", "tracex", client=client)


def _client_error(code: str):
    from botocore.exceptions import ClientError

    return ClientError({"Error": {"Code": code, "Message": "x"}}, "GetSecretValue")


@pytest.mark.parametrize("code", ["AccessDeniedException", "ExpiredTokenException", "ExpiredToken",
                                  "UnrecognizedClientException", "InvalidClientTokenId", "SignatureDoesNotMatch"])
def test_a_service_side_access_or_token_code_is_the_denial_answer(code: str) -> None:
    from tracex.infrastructure.secrets.store import SecretStoreDenied

    with pytest.raises(SecretStoreDenied):
        _aws_store(_client_error(code)).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


@pytest.mark.parametrize("code", ["ThrottlingException", "Throttling", "InternalServiceError", "InternalFailure",
                                  "ServiceUnavailable", "RequestTimeout", "RequestTimeoutException",
                                  "DecryptionFailure"])
def test_a_service_side_outage_code_is_the_retryable_answer(code: str) -> None:
    with pytest.raises(SecretStoreUnavailable):
        _aws_store(_client_error(code)).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


@pytest.mark.parametrize("code", ["ValidationException", "MissingParameter", "InvalidParameterType"])
def test_a_service_side_code_nothing_classified_is_our_bug(code: str) -> None:
    with pytest.raises(UnclassifiedStoreFault):
        _aws_store(_client_error(code)).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


def test_terminal_deployment_credentials_are_a_denial_and_never_an_outage() -> None:
    from botocore.exceptions import NoCredentialsError, PartialCredentialsError

    from tracex.infrastructure.secrets.store import SecretStoreDenied

    for error in (NoCredentialsError(), PartialCredentialsError(provider="env", cred_var="AWS_SECRET_ACCESS_KEY")):
        with pytest.raises(SecretStoreDenied):
            _aws_store(error).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


def test_refreshable_credentials_and_transport_are_retryable() -> None:
    from botocore.exceptions import (
        CredentialRetrievalError,
        EndpointConnectionError,
        ReadTimeoutError,
        TokenRetrievalError,
    )

    for error in (CredentialRetrievalError(provider="ec2", error_msg="metadata unavailable"),
                  TokenRetrievalError(provider="sso", error_msg="refresh failed"),
                  EndpointConnectionError(endpoint_url="https://secretsmanager.eu-west-1.amazonaws.com"),
                  ReadTimeoutError(endpoint_url="https://secretsmanager.eu-west-1.amazonaws.com")):
        with pytest.raises(SecretStoreUnavailable):
            _aws_store(error).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


def test_a_parameter_validation_error_from_our_own_call_is_our_bug() -> None:
    from botocore.exceptions import ParamValidationError

    with pytest.raises(UnclassifiedStoreFault):
        _aws_store(ParamValidationError(report="Invalid type for parameter SecretId")).get(
            "arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")
