"""AWS Secrets Manager backed key storage using the deployment's IAM credentials."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from tracex.infrastructure.secrets.store import InvalidSecretReference, SecretStoreDenied, SecretStoreMissing, SecretStoreUnavailable

for sdk_logger in ("boto3", "botocore", "urllib3"):
    logging.getLogger(sdk_logger).setLevel(logging.CRITICAL + 1)

log = logging.getLogger(__name__)

# What Secrets Manager answers for a secret that is gone, or scheduled for deletion (and for a malformed reference):
# the secret is as unavailable as it will get, and a retry does not change that.
GONE = frozenset({"ResourceNotFoundException", "InvalidRequestException"})

# What the service answers when the name it was given already exists. Every secret this store creates gets a fresh
# uuid name, so it means the create landed and only its answer was lost: the SDK's own retry asks again with the same
# name, which is the shape a lost response takes here.
EXISTS = "ResourceExistsException"

# What the service answers when the deployment's IAM policy does not allow the call. Retrying cannot grant a
# permission and nothing about the key is wrong, so it is a fault to fix rather than an outage to wait out.
DENIED = frozenset({"AccessDeniedException"})


class AwsSecretStore:
    def __init__(self, region: str | None, prefix: str, *, client: Any = None) -> None:
        self.prefix = prefix.rstrip("/") + "/"
        self.region = region
        self._client = client

    @cached_property
    def client(self) -> Any:
        if self._client is not None:
            return self._client
        return boto3.client(
            "secretsmanager", region_name=self.region,
            config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2, "mode": "standard"}),
        )

    def put(self, value: str) -> str:
        """Store the value and return the reference.

        A create the service refused created nothing. A create that failed any other way (a 5xx, a dropped connection,
        a read timeout, or the ``ResourceExistsException`` the SDK's retry earns when the first attempt landed and only
        its answer was lost) may have created the secret, and its ARN is then the one thing that was lost. Raising at
        that point would leave a secret holding a live key that nothing refers to, so the store adopts it when it is
        there and removes it when it cannot use it. A caller that retried would otherwise leave one orphan per attempt.
        """
        name = f"{self.prefix}{uuid4().hex}"
        try:
            result = self.client.create_secret(Name=name, SecretString=value)
        except ClientError as exc:
            if self._refused(exc):
                raise self._fault(exc) from None
            return self._reconcile(name)
        except Exception:
            return self._reconcile(name)
        arn = result.get("ARN") if isinstance(result, dict) else None
        if isinstance(arn, str) and arn.startswith("arn:"):
            return arn
        # The service created the secret and answered something this store cannot use as a reference: the secret is
        # still there, so it is adopted rather than left behind.
        return self._reconcile(name)

    @staticmethod
    def _refused(exc: ClientError) -> bool:
        """True when the service answered before it created anything: a 4xx that is not "already exists"."""
        if exc.response.get("Error", {}).get("Code") == EXISTS:
            return False
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return type(status) is int and 400 <= status < 500

    @staticmethod
    def _fault(exc: ClientError) -> Exception:
        """What a ClientError means for this store: a permission the deployment must fix, or an outage."""
        if exc.response.get("Error", {}).get("Code") in DENIED:
            return SecretStoreDenied()
        return SecretStoreUnavailable()

    def _reconcile(self, name: str) -> str:
        """The ARN of the secret this call created, or a store outage after removing what it cannot use."""
        try:
            described = self.client.describe_secret(SecretId=name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in GONE:
                raise SecretStoreUnavailable from None  # the create did not land: nothing was made to clean up
            self._discard(name)
            raise self._fault(exc) from None
        except Exception:
            self._discard(name)
            raise SecretStoreUnavailable from None
        arn = described.get("ARN") if isinstance(described, dict) else None
        if described.get("DeletedDate") is not None or not isinstance(arn, str) or not arn.startswith("arn:"):
            # Created, but on its way out or without a reference this store can hold: remove it now, because the
            # caller is about to be told the save failed and a secret nobody refers to is worse than none.
            self._discard(name)
            raise SecretStoreUnavailable from None
        return arn

    def _discard(self, name: str) -> None:
        """Remove a secret this call may have created. Best effort: the caller is already being told the save failed."""
        try:
            self.client.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
        except Exception:
            log.warning("A failed secret write may have left an unreferenced secret behind.")

    def get(self, ref: str) -> str:
        if not ref.startswith("arn:"):
            raise InvalidSecretReference("not a secret ARN")
        try:
            value = self.client.get_secret_value(SecretId=ref)["SecretString"]
            if not isinstance(value, str) or not value:
                raise ValueError
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in GONE:
                # ResourceNotFoundException means the secret is gone. InvalidRequestException is what AWS
                # answers for a secret scheduled for deletion (and for a malformed reference): neither is
                # fixed by trying again, so both take the permanent path instead of reading as an outage.
                raise SecretStoreMissing("secret not available") from None
            raise self._fault(exc) from None
        except Exception:
            raise SecretStoreUnavailable from None
        return value

    def delete(self, ref: str) -> None:
        if not ref.startswith("arn:"):
            return
        try:
            self.client.delete_secret(SecretId=ref, RecoveryWindowInDays=7)
        except ClientError as exc:
            # Gone, or already scheduled for deletion (AWS answers InvalidRequestException for that): the secret is
            # as deleted as it will get, so a retried or repeated delete is done, not an outage.
            if exc.response["Error"]["Code"] not in GONE:
                raise self._fault(exc) from None
        except Exception:
            raise SecretStoreUnavailable from None
