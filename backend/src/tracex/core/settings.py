"""Validated settings. Environment names only; no secrets in files (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from ipaddress import ip_network
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRACEX_", extra="ignore", env_file=None)

    database_url: str = "postgresql+psycopg://tracex:tracex@localhost:5432/tracex"
    object_store_dir: Path = Path("./.local-objects")
    secret_store_dir: Path = Path("./.local-secrets")
    secret_store_aws_region: str | None = None
    secret_store_aws_prefix: str = Field(default="tracex/model-connections", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9/_-]+$")
    model_profiles_path: Path | None = None
    model_verification_timeout_seconds: float = Field(default=10, gt=0, le=120)

    # Email and password sign-in (ADR-015). Values are the foundation defaults, not approved limits.
    password_min_length: int = 12
    password_max_length: int = 128
    lockout_threshold: int = 5
    lockout_seconds: int = 15 * 60
    reset_token_ttl_seconds: int = 30 * 60

    # Password reset delivery over SMTP (ADR-021). An empty host means no channel: development logs the token instead,
    # and any other environment refuses to start rather than pretending reset works.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = Field(default=SecretStr(""))
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: int = 10
    mail_from: str = "no-reply@localhost"
    mail_from_name: str = "TraceX"
    reset_link_base: str = "https://localhost/reset/confirm"
    # Development without SMTP only: log the live reset token. Off unless set, because a token in a log is an account takeover.
    dev_log_reset_token: bool = False

    session_secret: SecretStr = Field(default=SecretStr(""))
    session_ttl_seconds: int = 8 * 3600
    cookie_secure: bool = True
    allowed_origins: list[str] = ["https://localhost"]

    # Upload intent storage cutover (IMP-52). Off: the writer packs the version into the object key, which is the row
    # shape every deployment writes today. On: it stores the key and the version separately, in the column 0040 added.
    # Turning this on is not part of the change that introduces it: enablement is not authorised before a startup check
    # verifies the exact valid pair constraint, the compatible readers are confirmed running in the deployment, and the
    # owner approves the rollout separately.
    upload_version_column: bool = False

    # GitHub App read-only intake (R1.6). Off unless an App id is set. The private key is never a setting: it lives in
    # the secret store and this names its reference, read only when intake is on.
    github_app_id: str = ""
    github_app_key_ref: str = ""
    #: The App's slug, which is what its install URL is built from (https://github.com/apps/<slug>/installations/new).
    #: It is not the numeric id: GitHub routes an install by slug, and the id is what the API authenticates with.
    github_app_slug: str = ""
    github_app_client_id: str = ""
    github_app_client_secret: SecretStr = Field(default=SecretStr(""))
    github_timeout_seconds: float = Field(default=10, gt=0, le=60)

    # Alert watcher (F2): how often it checks, how long a still-firing alert waits before it is announced again, and the
    # optional webhook. The webhook URL is a credential for the channel, so it is a secret. Empty means log only.
    alert_interval_seconds: int = Field(default=60, ge=10, le=3600)
    alert_repeat_seconds: int = Field(default=900, ge=60, le=86400)
    alert_webhook_url: SecretStr = Field(default=SecretStr(""))

    analyzer_tool_root: Path | None = None
    # How many static-analysis tools one review may run at once (R1.7, F3). 1 is the serial baseline. Each tool is a
    # sandboxed process with its own memory limit, so the host needs room for this many.
    analyzer_parallelism: int = Field(default=1, ge=1, le=8)
    # Reuse a project's earlier tool result when every input is the same (R1.7, F3, ADR-038). On by default since the
    # phase 2 change; TRACEX_TOOL_CACHE_ENABLED=false gives the cold baseline back.
    tool_cache_enabled: bool = True

    log_level: str = "INFO"
    # Production unless said otherwise: a deployment that forgets the variable gets the strict behaviour (no dev-only
    # reset-token log, no test switches). Development has to be asked for, as compose.yaml and CI do. An unknown name
    # is refused at startup instead of being treated as some other environment. An empty value counts as unset.
    environment: Literal["development", "test", "staging", "production"] = "production"

    # The no-ZDR path the real-model journey needs (B7). A free OpenRouter endpoint cannot meet the shipped
    # zero-data-retention requirement, so the journey can only be exercised with the requirement off. E2E_* because
    # TRACEX_TEST_* already belongs to the credential-gated live tests, which relax their own adapter and nothing else:
    # one variable must not both relax a test's adapter and relax the application's policy. Off by default, honoured
    # only in development, and refused at startup anywhere else.
    e2e_allow_no_zdr: bool = False
    e2e_openrouter_model: str = ""
    e2e_openrouter_upstream: str = ""
    # The free entry's own ceiling. It used to inherit the paid entry's 30 seconds, a value chosen for a different
    # model: a reasoning model on a shared free pool spends that whole ceiling thinking and the call times out, which
    # the run then records as an outage. The test path names its own ceiling and the catalogue keeps its own.
    e2e_openrouter_timeout_seconds: float = Field(default=60, gt=0, le=120)

    # Connection bounds (ADR-035). Every connection the API, the worker and the purge open carries these, so a runaway
    # query or a transaction left idle cannot hold a pooled connection until Postgres or the client gives up. The
    # publish transaction widens its own statement bound to PUBLISH_STATEMENT_TIMEOUT_MS.
    statement_timeout_ms: int = Field(default=15_000, gt=0, le=3_600_000)
    idle_in_transaction_timeout_ms: int = Field(default=30_000, gt=0, le=3_600_000)

    # Addresses or networks of the proxies in front of the API. X-Forwarded-For is believed only from these peers, and
    # with none configured the header is ignored and the socket peer is the caller: the header is whatever the caller
    # sends unless a proxy we put there wrote it. compose.yaml sets the edge network it puts nginx on.
    trusted_proxies: list[str] = []

    @field_validator("secret_store_aws_region", "model_profiles_path", mode="before")
    @classmethod
    def _optional_config(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("secret_store_aws_prefix", mode="before")
    @classmethod
    def _aws_prefix(cls, value: object) -> object:
        return "tracex/model-connections" if value == "" else value

    @field_validator("model_verification_timeout_seconds", mode="before")
    @classmethod
    def _verify_timeout(cls, value: object) -> object:
        return 10 if value == "" else value

    @field_validator("trusted_proxies")
    @classmethod
    def _trusted_proxy_networks(cls, v: list[str]) -> list[str]:
        for entry in v:
            try:
                ip_network(entry.strip(), strict=False)
            except ValueError as exc:
                raise ValueError(f"TRACEX_TRUSTED_PROXIES is not an address or network: {entry}") from exc
        return [entry.strip() for entry in v]

    @field_validator("session_secret")
    @classmethod
    def _secret_length(cls, v: SecretStr) -> SecretStr:
        if v.get_secret_value() and len(v.get_secret_value()) < 32:
            raise ValueError("TRACEX_SESSION_SECRET must be at least 32 characters")
        return v

    @field_validator("environment", mode="before")
    @classmethod
    def _empty_environment_is_unset(cls, v: object) -> object:
        return "production" if isinstance(v, str) and not v.strip() else v

    @model_validator(mode="after")
    def _e2e_no_zdr_is_development_only(self) -> Settings:
        """Refuse the test switch anywhere but development, and refuse it without a model to use.

        A deployment that set it by accident has to hear about it at startup: the zero-data-retention requirement is
        the policy the product ships, and a flag that quietly relaxed it would be a silent downgrade.
        """
        if not self.e2e_allow_no_zdr:
            return self
        if self.environment != "development":
            raise ValueError(
                "TRACEX_E2E_ALLOW_NO_ZDR is a test-only switch for the real-model journey and is refused outside "
                "development: the zero-data-retention requirement is the shipped policy, not a setting")
        if not self.e2e_openrouter_model:
            raise ValueError(
                "TRACEX_E2E_OPENROUTER_MODEL must name the free model when TRACEX_E2E_ALLOW_NO_ZDR is set")
        if not self.e2e_openrouter_upstream:
            raise ValueError(
                "TRACEX_E2E_OPENROUTER_UPSTREAM must name the upstream the free model is served by when "
                "TRACEX_E2E_ALLOW_NO_ZDR is set")
        return self

    @property
    def github_enabled(self) -> bool:
        return bool(self.github_app_id)

    def require_github_key_ref(self) -> str:
        if self.github_enabled and not self.github_app_key_ref:
            raise RuntimeError("TRACEX_GITHUB_APP_KEY_REF is required when TRACEX_GITHUB_APP_ID is set")
        return self.github_app_key_ref

    def require_session_secret(self) -> bytes:
        value = self.session_secret.get_secret_value()
        if not value:
            raise RuntimeError("TRACEX_SESSION_SECRET is required")
        return value.encode("utf-8")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
