"""D2: the AWS Secrets Manager store against the error shapes the service really answers.

The store is built with a botocore client whose responses are stubbed, so the real client code parses real response
shapes (error codes, HTTP status, the ARN) and nothing leaves the process. Whether AWS answers with those codes is what
``test_aws_secret_store_live.py`` checks, with deployment credentials, and is skipped here.
"""

from __future__ import annotations

import boto3
import pytest
from botocore.stub import ANY, Stubber

from tracex.infrastructure.secrets.aws import AwsSecretStore
from tracex.infrastructure.secrets.store import SecretStoreUnavailable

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


def test_put_that_the_service_refuses_is_a_store_outage_and_never_echoes_the_value():
    store, stub = _store()
    stub.add_client_error("create_secret", "AccessDeniedException", "not allowed", 400)
    with stub, pytest.raises(SecretStoreUnavailable) as raised:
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
    with stub, pytest.raises(KeyError):
        store.get(ARN)


@pytest.mark.parametrize("code,status", [("AccessDeniedException", 400), ("ThrottlingException", 400),
                                         ("InternalServiceError", 500), ("DecryptionFailure", 400)])
def test_get_that_fails_for_any_other_reason_is_a_store_outage_not_a_missing_key(code, status):
    store, stub = _store()
    stub.add_client_error("get_secret_value", code, "x", status)
    with stub, pytest.raises(SecretStoreUnavailable):
        store.get(ARN)


def test_get_of_a_reference_that_is_not_an_arn_never_reaches_the_service():
    store, stub = _store()
    with stub, pytest.raises(KeyError):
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
        with pytest.raises(SecretStoreUnavailable):
            store.delete(ARN)
    store.delete("secret://local-ref")  # not an ARN: nothing to delete, no call made
