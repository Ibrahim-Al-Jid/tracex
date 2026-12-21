"""AWS Secrets Manager backed key storage using the deployment's IAM credentials."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import (
    ClientError,
    CredentialRetrievalError,
    HTTPClientError,
    NoCredentialsError,
    PartialCredentialsError,
    TokenRetrievalError,
)
from botocore.exceptions import (
    ConnectionError as BotoConnectionError,
)

from tracex.infrastructure.secrets.store import (
    InvalidSecretReference,
    SecretStoreDenied,
    SecretStoreMissing,
    SecretStoreUnavailable,
    UnclassifiedStoreFault,
)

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

# What the service answers when the deployment's IAM policy does not allow the call, or when the deployment's own
# credentials are expired or not recognised. Retrying cannot grant a permission and nothing about the stored key is
# wrong, so each is a fault for an operator to fix rather than an outage to wait out. The names are the service's own
# codes as botocore 1.44.17 passes them through; the SDK has no ExpiredToken exception class of its own in this version,
# which is why the expired cases appear here as codes rather than as classes.
DENIED = frozenset({
    "AccessDeniedException",
    "ExpiredTokenException",
    "ExpiredToken",
    "UnrecognizedClientException",
    "InvalidClientTokenId",
    "SignatureDoesNotMatch",
    # What Secrets Manager answers when it cannot decrypt the stored text with the KMS key: botocore 1.44.17 passes the
    # code through, and GetSecretValue's reference documents it as a 400. The cause is the key's policy, its state, or a
    # key this deployment may not use, and the remedy is an operator's - grant kms:Decrypt, re-enable the key, or
    # re-encrypt the secret. Asking again returns the same answer, so it is here and not in OUTAGE.
    "DecryptionFailure",
})

# The codes the write path answers as a denial: the set above, less DecryptionFailure, which a save keeps answering as
# an outage because that is what a caller got before this series. See _write_fault for why the two paths differ.
WRITE_DENIED = frozenset(DENIED - {"DecryptionFailure"})

# What the service answers when it is not answering now. The client is built with two total attempts in standard mode,
# so what arrives here is what is left after the SDK's own single retry: it is still transient, and the caller's retry is
# the one that can succeed later.
OUTAGE = frozenset({
    "ThrottlingException",
    "Throttling",
    "InternalServiceError",
    "InternalFailure",
    "ServiceUnavailable",
    "RequestTimeout",
    "RequestTimeoutException",
})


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
                raise self._write_fault(exc) from None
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
        """What a ClientError means for this store: the deployment's access, an outage, or a fault of ours."""
        code = exc.response.get("Error", {}).get("Code")
        if code in DENIED:
            return SecretStoreDenied()
        if code in OUTAGE:
            return SecretStoreUnavailable()
        return UnclassifiedStoreFault("the store answered with a code nothing classified")

    @staticmethod
    def _write_fault(exc: ClientError) -> Exception:
        """What a ClientError means on the write path, which keeps the answer a caller already got.

        A create, its reconcile, or a cleanup delete that fails with a code the write path does not name is answered as
        an outage, the way it was before this series typed the store's failures: the save answers unavailable and the
        caller may try again, instead of the fault reaching the envelope as an internal error. Only a read answers an
        unclassified code as our own fault, because a read is where a caller can be told which task it stopped.

        DecryptionFailure is the one code the two paths answer differently, and deliberately. A read calls it a denial,
        because the KMS key's policy or state is an operator's to fix. A save keeps the outage answer it gave before this
        series: that is the save contract staying as it was, not a claim that the KMS condition is transient, and the two
        answers are not asserting the same thing about the cause.
        """
        if exc.response.get("Error", {}).get("Code") in WRITE_DENIED:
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
            raise self._write_fault(exc) from None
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
        except (KeyError, ValueError):
            # The stored value is not a secret string: a binary-only or empty secret. Unchanged from before this series,
            # and deliberately not reclassified here, because what a caller should be told about it is not this batch's
            # decision. It is a stored-shape fault, so it is the outage answer rather than our own bug.
            raise SecretStoreUnavailable from None
        except (NoCredentialsError, PartialCredentialsError):
            # Terminal: the deployment has no credentials to reach the service with, or only part of a set. Permanent
            # until an operator fixes the deployment, and nothing about the stored key is wrong.
            raise SecretStoreDenied() from None
        except (CredentialRetrievalError, TokenRetrievalError):
            # Refreshable: a credential provider could not hand over a credential this time. Transient by nature, so it
            # is the outage answer and the caller may retry it.
            raise SecretStoreUnavailable from None
        except (BotoConnectionError, HTTPClientError):
            # Transport: the request never reached the service, or its answer never arrived. The client already retried
            # once; the caller's retry is the one that can succeed later.
            raise SecretStoreUnavailable from None
        except Exception:
            # Nothing above and nothing the port declares: our own bug, never an outage to wait out.
            raise UnclassifiedStoreFault("the credential read failed in a way nothing classified") from None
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
                raise self._write_fault(exc) from None
        except Exception:  # not a ClientError, so it carries no code the write path can classify: answered as an outage
            raise SecretStoreUnavailable from None
