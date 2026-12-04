"""AWS Secrets Manager backed key storage using the deployment's IAM credentials."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from tracex.infrastructure.secrets.store import SecretStoreUnavailable

for sdk_logger in ("boto3", "botocore", "urllib3"):
    logging.getLogger(sdk_logger).setLevel(logging.CRITICAL + 1)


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
        try:
            result = self.client.create_secret(Name=f"{self.prefix}{uuid4().hex}", SecretString=value)
            arn = result["ARN"]
            if not isinstance(arn, str) or not arn.startswith("arn:"):
                raise ValueError
        except Exception:
            raise SecretStoreUnavailable from None
        return arn

    def get(self, ref: str) -> str:
        if not ref.startswith("arn:"):
            raise KeyError("secret not available")
        try:
            value = self.client.get_secret_value(SecretId=ref)["SecretString"]
            if not isinstance(value, str) or not value:
                raise ValueError
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in {"ResourceNotFoundException", "InvalidRequestException"}:
                # ResourceNotFoundException means the secret is gone. InvalidRequestException is what AWS
                # answers for a secret scheduled for deletion (and for a malformed reference): neither is
                # fixed by trying again, so both take the permanent path instead of reading as an outage.
                raise KeyError("secret not available") from None
            raise SecretStoreUnavailable from None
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
            if exc.response["Error"]["Code"] not in {"ResourceNotFoundException", "InvalidRequestException"}:
                raise SecretStoreUnavailable from None
        except Exception:
            raise SecretStoreUnavailable from None
