"""D2: the AWS store against the real Secrets Manager. Skipped unless the deployment's credentials are supplied.

It creates one throwaway secret under a test prefix, reads it, schedules it for deletion and reads it again, which is
the only way to see which error AWS really answers for a secret scheduled for deletion (the store maps it to the
permanent path). Run it from ``backend`` with AWS credentials in the environment, in a region and account where the
test may create and delete secrets::

    TRACEX_TEST_AWS_SECRET_PREFIX=tracex/live-check AWS_REGION=eu-west-1 \
        python -m pytest tests/test_aws_secret_store_live.py -q -s

Pass means "1 passed": the value read back equals the value stored, a secret scheduled for deletion reads as a
permanent miss, and a reference that is not found reads as a permanent miss. The stored value is a random string that
is not a real credential and is never printed. The secret stays scheduled for deletion for 7 days (the store's own
recovery window); nothing else is left behind. Cost is a few Secrets Manager API calls and one secret for up to 7 days.
"""

from __future__ import annotations

import os
import secrets

import boto3
import pytest

from tracex.infrastructure.secrets.aws import AwsSecretStore

PREFIX = os.environ.get("TRACEX_TEST_AWS_SECRET_PREFIX")
REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or boto3.session.Session().region_name

pytestmark = [
    pytest.mark.skipif(not PREFIX, reason="TRACEX_TEST_AWS_SECRET_PREFIX is not set"),
    # Without a region the store would answer every call as an outage, which reads as a failing store, not a setup gap.
    pytest.mark.skipif(not REGION, reason="no AWS region: set AWS_REGION"),
]


def test_the_store_round_trips_and_maps_a_scheduled_deletion_to_a_permanent_miss() -> None:
    assert PREFIX is not None
    store = AwsSecretStore(REGION, PREFIX)
    value = "live-check-" + secrets.token_hex(16)
    ref = store.put(value)
    assert ref.startswith("arn:")
    assert store.get(ref) == value
    store.delete(ref)
    with pytest.raises(KeyError):
        store.get(ref)
    store.delete(ref)  # already scheduled: the store treats it as done, whatever AWS answers
    missing = ref.rsplit(":", 1)[0] + ":does-not-exist-" + secrets.token_hex(4)
    with pytest.raises(KeyError):
        store.get(missing)
