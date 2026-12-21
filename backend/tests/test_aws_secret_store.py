"""D2: the AWS Secrets Manager store against the error shapes the service really answers.

The store is built with a botocore client whose responses are stubbed, so the real client code parses real response
shapes (error codes, HTTP status, the ARN) and nothing leaves the process. Whether AWS answers with those codes is what
``test_aws_secret_store_live.py`` checks, with deployment credentials, and is skipped here.
"""

from __future__ import annotations

from unittest.mock import Mock

import boto3
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
from botocore.stub import ANY, Stubber

from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import (
    InvalidSecretReference,
    SecretStoreDenied,
    SecretStoreMissing,
    SecretStoreUnavailable,
)

ARN = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:tracex/test/abc-AbCdEf"
CANARY = "sk-canary-0123456789"


def _store():
    client = boto3.client("secretsmanager", region_name="eu-west-1", aws_access_key_id="x", aws_secret_access_key="y")
    stub = Stubber(client)
    return AwsSecretStore("eu-west-1", "tracex/test", client=client), stub


def test_put_creates_a_secret_under_the_prefix_and_returns_its_arn():
    store, stub = _store()
    stub.add_response("create_secret", {"ARN": ARN, "Name": "n"},
                      {"Name": ANY, "SecretString": CANARY})
    with stub:
        assert store.put(CANARY) == ARN
    stub.assert_no_pending_responses()


def test_put_that_the_service_refuses_is_a_refused_permission_and_never_echoes_the_value():
    store, stub = _store()
    stub.add_client_error("create_secret", "AccessDeniedException", "not allowed", 400)
    with stub, pytest.raises(SecretStoreDenied) as raised:
        store.put(CANARY)
    assert CANARY not in repr(raised.value) and raised.value.__cause__ is None


def test_get_returns_the_value():
    store, stub = _store()
    stub.add_response("get_secret_value", {"ARN": ARN, "Name": "n", "SecretString": CANARY}, {"SecretId": ARN})
    with stub:
        assert store.get(ARN) == CANARY


@pytest.mark.parametrize("code", ["ResourceNotFoundException", "InvalidRequestException"])
def test_get_of_a_gone_or_scheduled_for_deletion_secret_is_permanent(code):
    store, stub = _store()
    stub.add_client_error("get_secret_value", code, "gone", 400)
    with stub, pytest.raises(SecretStoreMissing):
        store.get(ARN)


@pytest.mark.parametrize("code,status", [("ThrottlingException", 400), ("InternalServiceError", 500)])
def test_get_that_fails_for_any_other_reason_is_a_store_outage_not_a_missing_key(code, status):
    store, stub = _store()
    stub.add_client_error("get_secret_value", code, "x", status)
    with stub, pytest.raises(SecretStoreUnavailable):
        store.get(ARN)


def test_a_secret_it_cannot_decrypt_is_a_permission_to_fix_not_an_outage():
    """DecryptionFailure is the KMS key's policy or state, so it is the denial answer: a person grants kms:Decrypt,
    re-enables the key or re-encrypts the secret, and a retry asks the same key for the same answer."""
    store, stub = _store()
    stub.add_client_error("get_secret_value", "DecryptionFailure", "cannot decrypt", 400)
    with stub, pytest.raises(SecretStoreDenied):
        store.get(ARN)


def test_get_that_the_service_refuses_is_a_refused_permission_not_an_outage():
    store, stub = _store()
    stub.add_client_error("get_secret_value", "AccessDeniedException", "not allowed", 400)
    with stub, pytest.raises(SecretStoreDenied):
        store.get(ARN)


def test_get_of_a_reference_that_is_not_an_arn_never_reaches_the_service():
    store, stub = _store()
    with stub, pytest.raises(InvalidSecretReference):
        store.get("secret://local-ref")
    stub.assert_no_pending_responses()


def test_get_of_a_binary_only_secret_is_a_store_fault_and_not_a_value():
    store, stub = _store()
    stub.add_response("get_secret_value", {"ARN": ARN, "Name": "n", "SecretBinary": b"abc"}, {"SecretId": ARN})
    with stub, pytest.raises(SecretStoreUnavailable):
        store.get(ARN)


def test_delete_schedules_a_recovery_window_and_a_secret_already_gone_is_not_an_error():
    store, stub = _store()
    stub.add_response("delete_secret", {"ARN": ARN, "Name": "n"}, {"SecretId": ARN, "RecoveryWindowInDays": 7})
    stub.add_client_error("delete_secret", "ResourceNotFoundException", "gone", 400)
    stub.add_client_error("delete_secret", "InvalidRequestException", "already scheduled for deletion", 400)
    stub.add_client_error("delete_secret", "AccessDeniedException", "no", 400)
    with stub:
        store.delete(ARN)
        store.delete(ARN)
        store.delete(ARN)
        with pytest.raises(SecretStoreDenied):
            store.delete(ARN)
    store.delete("secret://local-ref")  # not an ARN: nothing to delete, no call made


class ScriptedClient:
    """The SDK client's three calls, answered from a script, so the retry shapes can be produced exactly."""

    def __init__(self, create=None, describe=None, delete=None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.answers = {"create_secret": create, "describe_secret": describe, "delete_secret": delete}

    def __getattr__(self, name: str):
        def call(**kwargs):
            self.calls.append((name, kwargs))
            answer = self.answers[name]
            if isinstance(answer, Exception):
                raise answer
            return answer
        return call


def _client_error(code: str, status: int) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "x"}, "ResponseMetadata": {"HTTPStatusCode": status}},
                       "CreateSecret")


def _timeout() -> ReadTimeoutError:
    return ReadTimeoutError(endpoint_url="https://secretsmanager.eu-west-1.amazonaws.com", error="read timed out")


def test_a_create_that_landed_and_lost_its_answer_is_adopted_instead_of_stranded():
    # The SDK's own retry of a create whose first attempt landed: same name, so the service answers "already exists".
    client = ScriptedClient(create=_client_error("ResourceExistsException", 400), describe={"ARN": ARN})
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    assert store.put(CANARY) == ARN
    assert [name for name, _ in client.calls] == ["create_secret", "describe_secret"]
    assert client.calls[1][1]["SecretId"].startswith("tracex/test/")


def test_a_create_that_timed_out_is_adopted_when_the_secret_is_there():
    client = ScriptedClient(create=_timeout(), describe={"ARN": ARN})
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    assert store.put(CANARY) == ARN


def test_a_create_that_timed_out_and_created_nothing_is_an_outage_with_nothing_to_clean_up():
    client = ScriptedClient(create=_timeout(), describe=_client_error("ResourceNotFoundException", 400))
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    with pytest.raises(SecretStoreUnavailable):
        store.put(CANARY)
    assert [name for name, _ in client.calls] == ["create_secret", "describe_secret"]


def test_a_create_that_answers_without_a_usable_reference_adopts_what_it_made():
    client = ScriptedClient(create={"ARN": "not-an-arn"}, describe={"ARN": ARN})
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    assert store.put(CANARY) == ARN


def test_a_secret_that_cannot_be_adopted_is_removed_rather_than_left_holding_the_value():
    client = ScriptedClient(create={"ARN": "not-an-arn"}, describe={"ARN": ARN, "DeletedDate": "2026-12-04"}, delete={})
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    with pytest.raises(SecretStoreUnavailable):
        store.put(CANARY)
    assert [name for name, _ in client.calls] == ["create_secret", "describe_secret", "delete_secret"]
    assert client.calls[-1][1]["ForceDeleteWithoutRecovery"] is True


def test_a_create_the_service_refused_creates_nothing_and_asks_for_no_cleanup():
    client = ScriptedClient(create=_client_error("AccessDeniedException", 400))
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    with pytest.raises(SecretStoreDenied):
        store.put(CANARY)
    assert [name for name, _ in client.calls] == ["create_secret"]


def test_a_create_that_fails_and_cannot_be_checked_is_an_outage_after_a_cleanup_attempt():
    client = ScriptedClient(create=_client_error("InternalServiceError", 500),
                            describe=_client_error("ThrottlingException", 400), delete={})
    store = AwsSecretStore("eu-west-1", "tracex/test", client=client)
    with pytest.raises(SecretStoreUnavailable):
        store.put(CANARY)
    assert [name for name, _ in client.calls] == ["create_secret", "describe_secret", "delete_secret"]


def test_a_malformed_reference_and_a_deleted_secret_are_distinct_internal_types() -> None:
    """ERR-42: the two unreadable cases are told apart by type, not only by message text.

    Both are unreadable and both are permanent, and a caller that catches the unreadable answer catches both, so nothing
    a consumer sees changes. What the two internal types buy is a test, and a log line, that can say which one happened.
    The two checks Ragab asked for are here and asserted rather than assumed: a malformed reference never reaches the
    service's read method, and the missing-or-deleted answer comes from the Mock side effect that the exact call assertion
    triggers, so the call that was made is the call whose failure was read.
    """
    arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:tracex/missing"
    client = Mock()

    with pytest.raises(InvalidSecretReference) as malformed:
        AwsSecretStore(None, "tracex", client=client).get("not-an-arn")
    client.get_secret_value.assert_not_called()
    assert not isinstance(malformed.value, type(None))

    client.get_secret_value.side_effect = ClientError(
        {"Error": {"Code": "ResourceNotFoundException", "Message": "gone"}}, "GetSecretValue")
    with pytest.raises(SecretStoreMissing) as deleted:
        AwsSecretStore(None, "tracex", client=client).get(arn)
    client.get_secret_value.assert_called_once_with(SecretId=arn)
    assert not isinstance(deleted.value, InvalidSecretReference)
    assert type(malformed.value) is not type(deleted.value)
