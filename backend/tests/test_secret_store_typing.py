"""ERR-42: the secret store's failures are typed, and nothing unclassified reads as an outage.

The port declares ``SecretStoreUnavailable`` and ``SecretStoreDenied``, and both adapters used to answer a bad or an
unreadable reference with a bare ``KeyError``. The two call sites compensated by catching ``KeyError``, so nothing was
wrong on the wire, but a ``KeyError`` from a store now means a bug rather than a missing key, and a third answer exists
for the credential that cannot be used: ``SecretStoreMissing``.

The three answers, and what each means at the two call sites:
* ``SecretStoreMissing``: the credential cannot be read, permanent, the key has to be replaced;
* ``SecretStoreDenied``: the deployment's permission is wrong, permanent, nothing wrong with the key;
* ``SecretStoreUnavailable`` (and any other failure to read the store): the answer the base already gave, transient and
  retryable, never the degraded fallback.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError
from tests.test_model_gateway import CANARY, CONNECTION, gateway, request

from tracex.agents.models.budget import ReviewBudget
from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import (
    InvalidSecretReference,
    LocalSecretStore,
    SecretStoreDenied,
    SecretStoreMissing,
    SecretStoreUnavailable,
    SecretStoreUnreadable,
)

KEY_MATERIAL = b"0123456789abcdef0123456789abcdef"


def _store(tmp_path: Path, material: bytes = KEY_MATERIAL) -> LocalSecretStore:
    return LocalSecretStore(tmp_path / "secrets", material)


# ---- the local adapter ----------------------------------------------------------------------------------------

def test_a_reference_the_local_store_did_not_issue_is_not_readable(tmp_path: Path) -> None:
    with pytest.raises(InvalidSecretReference):
        _store(tmp_path).get("not-a-reference")


def test_a_secret_that_is_not_there_is_not_readable(tmp_path: Path) -> None:
    with pytest.raises(SecretStoreMissing):
        _store(tmp_path).get("secret://" + "0" * 32)


def test_a_secret_written_under_other_key_material_is_not_readable(tmp_path: Path) -> None:
    ref = _store(tmp_path).put("provider-key-value")
    with pytest.raises(SecretStoreMissing):
        _store(tmp_path, b"another-material-another-material").get(ref)


def test_the_local_store_raises_none_of_its_answers_as_a_key_error(tmp_path: Path) -> None:
    """A KeyError from a store has to mean a bug, so none of the three answers is one."""
    store = _store(tmp_path)
    for call in (lambda: store.get("not-a-reference"), lambda: store.get("secret://" + "0" * 32)):
        with pytest.raises(SecretStoreUnreadable) as raised:
            call()
        assert not isinstance(raised.value, KeyError)


# ---- the AWS adapter ------------------------------------------------------------------------------------------

def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": CANARY}}, "GetSecretValue")


def _aws(client: Mock) -> AwsSecretStore:
    return AwsSecretStore("eu-west-1", "tracex", client=client)


def test_the_aws_store_reads_only_arns_it_issued() -> None:
    client = Mock()
    with pytest.raises(InvalidSecretReference):
        _aws(client).get("not-an-arn")
    client.get_secret_value.assert_not_called()


def test_a_secret_aws_reports_gone_is_not_readable() -> None:
    client = Mock()
    client.get_secret_value.side_effect = _client_error("ResourceNotFoundException")
    with pytest.raises(SecretStoreMissing):
        _aws(client).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


def test_a_denied_call_is_a_permission_and_a_throttled_one_is_an_outage() -> None:
    denied = Mock()
    denied.get_secret_value.side_effect = _client_error("AccessDeniedException")
    with pytest.raises(SecretStoreDenied):
        _aws(denied).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")

    throttled = Mock()
    throttled.get_secret_value.side_effect = _client_error("ThrottlingException")
    with pytest.raises(SecretStoreUnavailable):
        _aws(throttled).get("arn:aws:secretsmanager:eu-west-1:1:secret:tracex/x")


# ---- the generation path --------------------------------------------------------------------------------------

def _gateway_with_store_failure(error: BaseException):  # noqa: ANN202
    model_gateway, adapter = gateway(generate=AsyncMock())
    secrets = Mock()
    secrets.get.side_effect = error
    model_gateway.secrets = secrets
    return model_gateway, adapter


def _generate(model_gateway) -> object:  # noqa: ANN001
    return asyncio.run(model_gateway.generate(CONNECTION, request(), ReviewBudget(12, 24_000), uuid4()))


def test_an_unreadable_secret_is_permanent_and_asks_no_provider() -> None:
    model_gateway, adapter = _gateway_with_store_failure(SecretStoreMissing("secret not available"))
    result = _generate(model_gateway)
    assert result.error.code == "credential_unavailable"
    assert result.error.retryable is False
    adapter.generate.assert_not_awaited()


def test_a_store_outage_is_retryable_and_never_the_degraded_fallback() -> None:
    model_gateway, adapter = _gateway_with_store_failure(SecretStoreUnavailable())
    result = _generate(model_gateway)
    assert result.error.code == "secret_store_unavailable"
    assert result.error.retryable is True
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


def test_a_denied_store_is_permanent_and_never_the_degraded_fallback() -> None:
    model_gateway, adapter = _gateway_with_store_failure(SecretStoreDenied())
    result = _generate(model_gateway)
    assert result.error.code == "secret_store_denied"
    assert result.error.retryable is False
    assert result.fallback is None
    adapter.generate.assert_not_awaited()


def test_a_missing_credential_and_an_invalid_reference_are_distinguishable_without_new_words(tmp_path) -> None:
    """Both are unreadable and both are permanent, and a reader can still tell which one happened.

    No new public vocabulary is added for the distinction: the two are siblings under one internal base, so a caller
    that answers both the same way catches the base, and a caller that has to tell them apart catches the sibling it
    means. Neither is defined as a special case of the other, and no public code moves.
    """
    store = _store(tmp_path)
    missing_ref = "secret://" + "0" * 32
    with pytest.raises(InvalidSecretReference) as invalid:
        store.get("not-a-reference")
    with pytest.raises(SecretStoreMissing) as absent:
        store.get(missing_ref)
    assert "invalid secret reference" in str(invalid.value)
    assert "secret not available" in str(absent.value)
    assert str(invalid.value) != str(absent.value)
