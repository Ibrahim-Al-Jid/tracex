"""Physical R1 schema (SQLAlchemy Core). Source of truth for ``migrations/versions/0001_r1_core.py``.

Rules from Blueprint 03 'Physical schema conventions':
* UUID primary keys, ``timestamptz`` UTC, ``bigint`` counters, ``numeric(10,4)`` cost, ``numeric(3,1)`` CVSS.
* Every project-scoped table carries ``project_id`` and references parents through composite
  ``(project_id, id)`` keys. Run-scoped links also enforce the same ``run_id``.
* Unique constraints of the dictionary are mandatory; CHECK constraints cover states, counters,
  score range and ordered timestamps. Every foreign key is indexed.
* No cascading deletes. Tables first used after R1 are not created here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
metadata = sa.MetaData(naming_convention=NAMING)

UUID = sa.Uuid(as_uuid=True)
TS = sa.DateTime(timezone=True)
JSONB = pg.JSONB()


def _in(col: str, values: Sequence[str]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


# --- state vocabularies (single source for CHECKs, services and tests) ---------------------------
RUN_STATES = ("queued", "preparing", "running", "validating", "publishing", "completed", "partial", "failed", "cancelled")
RUN_TERMINAL = ("completed", "partial", "failed", "cancelled")
JOB_STATES = ("queued", "leased", "succeeded", "failed", "cancelled")
STAGE_STATES = ("queued", "running", "completed", "skipped", "failed", "cancelled")
COVERAGE_STATES = ("executed", "skipped", "unsupported", "not_applicable", "failed", "budget_limited")
VALIDATION_STATES = ("validated", "needs_review", "rejected")
CANDIDATE_DISPOSITIONS = ("open", "validated", "needs_review", "rejected")
UPLOAD_STATES = ("pending", "finalized", "expired", "rejected")
PROJECT_STATES = ("active", "deleting", "deleted")
ACCOUNT_STATES = ("active", "disabled")
CRITICALITY = ("unknown", "low", "medium", "high", "critical")
# How an asset is reached, as its owner declares it (ADR-036). Code cannot confirm internet exposure, so the declaration is
# the only input, and the default is "unknown", which escalates nothing.
EXPOSURES = ("unknown", "internal", "internet")


def _col_id() -> sa.Column[Any]:
    return sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _created() -> sa.Column[Any]:
    return sa.Column("created_at", TS, nullable=False, server_default=sa.func.now())


def _updated() -> sa.Column[Any]:
    return sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now(), onupdate=sa.func.now())


def c(name: str, type_: Any, *, nullable: bool = False, default: Any = None, **kw: Any) -> sa.Column[Any]:
    server_default: Any = None
    if default is not None:
        server_default = default if isinstance(default, sa.sql.elements.ClauseElement) else sa.text(str(default))
    return sa.Column(name, type_, nullable=nullable, server_default=server_default, **kw)


def table(
    name: str,
    *items: Any,
    scoped: bool = True,
    mutable: bool = False,
    run_scoped_parent: bool = False,
    snapshot_scoped_parent: bool = False,
) -> sa.Table:
    cols: list[Any] = [_col_id()]
    if scoped:
        cols.append(sa.Column("project_id", UUID, nullable=False))
    cols.extend(items)
    cols.append(_created())
    if mutable:
        cols.append(_updated())
    extra: list[Any] = []
    if scoped:
        extra.append(sa.UniqueConstraint("project_id", "id"))
        extra.append(sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"))
    if run_scoped_parent:
        extra.append(sa.UniqueConstraint("project_id", "run_id", "id"))
    if snapshot_scoped_parent:
        extra.append(sa.UniqueConstraint("project_id", "snapshot_id", "id"))
    return sa.Table(name, metadata, *cols, *extra)


def _fk_name(src: str, cols: Sequence[str], parent: str) -> str:
    return f"fk_{src}_{'_'.join(cols)}_{parent}"[:63]


def project_fk(t: sa.Table, col: str, parent: str) -> None:
    """Composite (project_id, col) -> parent(project_id, id)."""
    t.append_constraint(
        sa.ForeignKeyConstraint(
            ["project_id", col], [f"{parent}.project_id", f"{parent}.id"], ondelete="RESTRICT",
            name=_fk_name(t.name, ["project_id", col], parent),
        )
    )


def run_fk(t: sa.Table, col: str, parent: str) -> None:
    """Composite (project_id, run_id, col) -> parent(project_id, run_id, id): same project and same run."""
    t.append_constraint(
        sa.ForeignKeyConstraint(
            ["project_id", "run_id", col], [f"{parent}.project_id", f"{parent}.run_id", f"{parent}.id"],
            ondelete="RESTRICT", name=_fk_name(t.name, ["project_id", "run_id", col], parent),
        )
    )


def snapshot_fk(t: sa.Table, col: str, parent: str) -> None:
    t.append_constraint(
        sa.ForeignKeyConstraint(
            ["project_id", "snapshot_id", col], [f"{parent}.project_id", f"{parent}.snapshot_id", f"{parent}.id"],
            ondelete="RESTRICT", name=_fk_name(t.name, ["project_id", "snapshot_id", col], parent),
        )
    )


def account_fk(col: str = "account_id", nullable: bool = False) -> sa.Column[Any]:
    return sa.Column(col, UUID, sa.ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=nullable)


def check(t: sa.Table, name: str, expr: str) -> None:
    t.append_constraint(sa.CheckConstraint(expr, name=name))


def _index_foreign_keys() -> None:
    for t in list(metadata.tables.values()):
        covered = {tuple(ix.columns.keys()) for ix in t.indexes}
        for fk in t.foreign_key_constraints:
            cols = tuple(fk.column_keys)
            if any(tuple(list(u.columns.keys())[: len(cols)]) == cols for u in t.constraints if isinstance(u, sa.UniqueConstraint)):
                continue
            if cols in covered:
                continue
            sa.Index(f"ix_{t.name}_{'_'.join(cols)}"[:63], *[t.c[k] for k in cols])
            covered.add(cols)


# --- identity -------------------------------------------------------------------------------------
accounts = table(
    "accounts", c("email", sa.Text), c("password_hash", sa.Text, nullable=True), c("display_name", sa.Text, nullable=True),
    c("username", sa.Text, nullable=True), c("default_model", JSONB, nullable=True),
    c("status", sa.Text, default="'active'"), c("failed_login_count", sa.Integer, default="0"),
    c("locked_until", TS, nullable=True),
    # D7's code-sharing choice. False is the safe default and the only value a scan created before this column
    # existed can mean: no source text leaves for a model provider unless the account turned this on.
    c("share_code_with_models", sa.Boolean, default="false"),
    scoped=False, mutable=True,
)
accounts.append_constraint(sa.UniqueConstraint("email"))
accounts.append_constraint(sa.UniqueConstraint("username", name="uq_accounts_username"))
check(accounts, "status", _in("status", ACCOUNT_STATES))
check(accounts, "email_normalised", "email = lower(btrim(email)) AND length(email) BETWEEN 3 AND 254")
check(accounts, "failed_login_count_nonnegative", "failed_login_count >= 0")
check(accounts, "username_shape", "username IS NULL OR username ~ '^[a-z0-9][a-z0-9_.-]{2,31}$'")

# Only a SHA-256 hash of the reset token is stored. A token is single use and expires.
password_reset_tokens = table(
    "password_reset_tokens", account_fk(), c("token_hash", sa.Text), c("expires_at", TS), c("used_at", TS, nullable=True),
    scoped=False,
)
password_reset_tokens.append_constraint(sa.UniqueConstraint("token_hash"))

sessions = table(
    "sessions", account_fk(), c("token_hash", sa.Text), c("expires_at", TS),
    c("revoked_at", TS, nullable=True),
    # One install attempt in flight: the hash of its state, where to send the browser back to, and when it was issued.
    c("github_install_state_hash", sa.Text, nullable=True), c("github_install_project_id", UUID, nullable=True),
    c("github_install_started_at", TS, nullable=True), scoped=False,
)
sessions.append_constraint(sa.UniqueConstraint("token_hash"))
check(sessions, "expiry_after_creation", "expires_at > created_at")

model_connections = table(
    "model_connections", account_fk(), c("provider", sa.Text), c("secret_ref", sa.Text),
    c("capability", JSONB, default="'{}'::jsonb"), c("status", sa.Text, default="'pending_verification'"),
    c("verification_attempt_id", UUID, nullable=True), c("verification_deadline", TS, nullable=True),
    c("verified_at", TS, nullable=True), c("verification_error_code", sa.Text, nullable=True),
    c("verification_duration_ms", sa.Integer, nullable=True), c("revoked_at", TS, nullable=True),
    scoped=False, mutable=True,
)
check(model_connections, "status", _in("status", (
    "pending_verification", "verifying", "ready", "invalid", "revoked", "rate_limited", "unavailable",
    "timeout", "malformed_response", "model_not_available", "error",
)))
check(model_connections, "verification_claim",
      "(status = 'verifying') = (verification_attempt_id IS NOT NULL) AND (status = 'verifying') = (verification_deadline IS NOT NULL)")
check(model_connections, "verification_duration", "verification_duration_ms >= 0")
check(model_connections, "revocation", "revoked_at IS NULL OR status = 'revoked'")

# Verification history: an append-only audit trail of every verification attempt.
# model_connections holds only the latest state; this table preserves prior attempts.
model_connection_verification_history = sa.Table(
    "model_connection_verification_history", metadata,
    _col_id(),
    sa.Column("model_connection_id", UUID, sa.ForeignKey("model_connections.id", ondelete="RESTRICT"), nullable=False),
    c("provider", sa.Text),
    c("status", sa.Text),
    c("error_code", sa.Text, nullable=True),
    c("verified_at", TS, nullable=True),
    c("duration_ms", sa.Integer, nullable=True),
    c("attempt_id", UUID, nullable=True),
    _created(),
)
sa.Index("ix_model_connection_verification_history_conn_id", model_connection_verification_history.c.model_connection_id)

github_connections = table(
    "github_connections", account_fk(), c("install_id", sa.Text), c("permissions", JSONB, default="'{}'::jsonb"),
    c("state", sa.Text, default="'active'"), scoped=False, mutable=True,
)
github_connections.append_constraint(sa.UniqueConstraint("account_id", "install_id"))
check(github_connections, "state", _in("state", ("active", "revoked")))

# --- projects and inputs --------------------------------------------------------------------------
projects = table(
    "projects", account_fk(), c("name", sa.Text), c("retention_policy", sa.Text, default="'default'"),
    c("state", sa.Text, default="'active'"), scoped=False, mutable=True,
)
check(projects, "state", _in("state", PROJECT_STATES))
check(projects, "name_not_blank", "length(btrim(name)) > 0")
sa.Index("ix_projects_account_id_state", projects.c.account_id, projects.c.state)

# Idempotency-Key records (ADR-026). One row per (actor, action, scope, key) that replays the response of the
# first successful mutation. ``scope_id`` is the project for project-scoped actions and the account for
# account-scoped ones, so the unique constraint can stay a plain one (a nullable ``project_id`` would let a
# duplicate through: PostgreSQL treats NULLs as distinct).
idempotency_records = sa.Table(
    "idempotency_records", metadata,
    _col_id(),
    sa.Column("account_id", UUID, sa.ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True),
    sa.Column("scope_id", UUID, nullable=False),
    c("action", sa.Text), c("idempotency_key", sa.Text), c("request_digest", sa.Text),
    c("status_code", sa.Integer), c("response_body", JSONB),
    _created(),
    sa.UniqueConstraint("account_id", "action", "scope_id", "idempotency_key", name="uq_idempotency_records_scope_key"),
)
check(idempotency_records, "key_len", "length(idempotency_key) BETWEEN 8 AND 128")
check(idempotency_records, "action_len", "length(action) BETWEEN 1 AND 64")
check(idempotency_records, "digest_sha256", "request_digest ~ '^[0-9a-f]{64}$'")
check(idempotency_records, "status_range", "status_code BETWEEN 100 AND 599")

# Shared rate limit buckets (R1.1, ADR-016): one row per (action, bucket key). Not project data, so it has no
# project_id and the purge never touches it. The migration creates it UNLOGGED; that is a storage choice the
# metadata comparison does not see.
rate_limit_buckets = sa.Table(
    "rate_limit_buckets", metadata,
    c("action", sa.Text, primary_key=True), c("bucket_key", sa.Text, primary_key=True),
    c("tokens", sa.Float), sa.Column("refilled_at", TS, nullable=False),
)
check(rate_limit_buckets, "action_len", "length(action) BETWEEN 1 AND 64")
check(rate_limit_buckets, "key_len", "length(bucket_key) BETWEEN 1 AND 128")
check(rate_limit_buckets, "tokens_nonneg", "tokens >= 0")
sa.Index("ix_rate_limit_buckets_refilled_at", rate_limit_buckets.c.refilled_at)

assets = table("assets", c("kind", sa.Text), c("identifier", sa.Text), c("criticality", sa.Text, default="'unknown'"),
               c("exposure", sa.Text, default="'unknown'"), mutable=True)
assets.append_constraint(sa.UniqueConstraint("project_id", "kind", "identifier"))
check(assets, "criticality", _in("criticality", CRITICALITY))
check(assets, "exposure", _in("exposure", EXPOSURES))
check(assets, "kind", _in("kind", ("source",)))  # R2 adds url/openapi through a migration

artifacts = table("artifacts", c("asset_id", UUID), c("kind", sa.Text), c("label", sa.Text))
project_fk(artifacts, "asset_id", "assets")
check(artifacts, "kind", _in("kind", ("zip", "github")))

artifact_versions = table(
    "artifact_versions", c("artifact_id", UUID), c("object_key", sa.Text), c("object_version", sa.Text),
    c("digest", sa.Text), c("size_bytes", sa.BigInteger), c("provenance", JSONB, default="'{}'::jsonb"),
)
project_fk(artifact_versions, "artifact_id", "artifacts")
# Unique per artifact, not per project: two artifacts whose bytes are identical reference one stored object
# version, so the same (object_key, object_version) legitimately appears on more than one row (ADR-028).
artifact_versions.append_constraint(
    sa.UniqueConstraint("project_id", "artifact_id", "object_key", "object_version",
                        name="uq_artifact_versions_project_artifact_object_version")
)
check(artifact_versions, "digest_sha256", "digest ~ '^[0-9a-f]{64}$'")
check(artifact_versions, "size_nonnegative", "size_bytes >= 0")

upload_intents = table(
    "upload_intents", c("asset_id", UUID), account_fk("created_by"), c("artifact_kind", sa.Text), c("object_key", sa.Text),
    c("expected_digest", sa.Text), c("expected_size", sa.BigInteger), c("expires_at", TS),
    c("state", sa.Text, default="'pending'"), c("reuse_object_key", sa.Text, nullable=True),
    c("reuse_object_version", sa.Text, nullable=True), mutable=True,
)
project_fk(upload_intents, "asset_id", "assets")
upload_intents.append_constraint(sa.UniqueConstraint("object_key"))
check(upload_intents, "reuse_pair", "(reuse_object_key IS NULL) = (reuse_object_version IS NULL)")
check(upload_intents, "state", _in("state", UPLOAD_STATES))
check(upload_intents, "digest_sha256", "expected_digest ~ '^[0-9a-f]{64}$'")
check(upload_intents, "size_positive", "expected_size > 0")

source_snapshots = table(
    "source_snapshots", c("artifact_version_id", UUID), c("normalized_digest", sa.Text),
    c("commit_sha", sa.Text, nullable=True), c("inventory_ref", sa.Text, nullable=True),
    c("exclusions", JSONB, default="'[]'::jsonb"),
)
project_fk(source_snapshots, "artifact_version_id", "artifact_versions")
sa.Index("ix_source_snapshots_artifact_latest", source_snapshots.c.project_id, source_snapshots.c.artifact_version_id,
         source_snapshots.c.created_at, source_snapshots.c.id)
check(source_snapshots, "digest_sha256", "normalized_digest ~ '^[0-9a-f]{64}$'")

# --- reviews, runs, jobs --------------------------------------------------------------------------
reviews = table("reviews", c("request_digest", sa.Text), c("idempotency_key", sa.Text), account_fk("requested_by"))
reviews.append_constraint(sa.UniqueConstraint("project_id", "requested_by", "idempotency_key"))
check(reviews, "idempotency_key_len", "length(idempotency_key) BETWEEN 8 AND 128")
sa.Index("ix_reviews_project_id_created_at", reviews.c.project_id, reviews.c.created_at)

review_runs = table(
    "review_runs", c("review_id", UUID), c("state", sa.Text, default="'queued'"), c("manifest_id", UUID, nullable=True),
    c("attempt", sa.Integer, default="1"), c("started_at", TS, nullable=True), c("ended_at", TS, nullable=True),
    # The account-scoped model connection this scan was created with (D5's "the planner picks the connection
    # when the scan is created"). Null means the scan runs the deterministic checks only, which is what every
    # scan did before this column existed. It is the connection the worker resolves credentials through; the
    # key itself never leaves the secret store.
    sa.Column("model_connection_id", UUID, sa.ForeignKey("model_connections.id", ondelete="RESTRICT"),
              nullable=True),
    c("selected_model", JSONB, nullable=True),
    mutable=True,
)
project_fk(review_runs, "review_id", "reviews")
review_runs.append_constraint(sa.UniqueConstraint("project_id", "review_id", "attempt"))
check(review_runs, "state", _in("state", RUN_STATES))
check(review_runs, "attempt_positive", "attempt >= 1")
check(review_runs, "ordered_timestamps", "ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at")
check(review_runs, "terminal_has_end", f"({_in('state', RUN_TERMINAL)}) = (ended_at IS NOT NULL)")
sa.Index("ix_review_runs_project_id_state_created_at", review_runs.c.project_id, review_runs.c.state, review_runs.c.created_at)

run_manifests = table(
    "run_manifests", c("run_id", UUID), c("schema_version", sa.Integer), c("classifier_version", sa.Text),
    c("versions", JSONB), c("budgets", JSONB), c("config_digest", sa.Text),
)
project_fk(run_manifests, "run_id", "review_runs")
run_manifests.append_constraint(sa.UniqueConstraint("run_id"))
check(run_manifests, "schema_version_positive", "schema_version >= 1")
review_runs.append_constraint(
    sa.ForeignKeyConstraint(
        ["project_id", "manifest_id"], ["run_manifests.project_id", "run_manifests.id"], ondelete="RESTRICT",
        deferrable=True, initially="DEFERRED", use_alter=True, name="fk_review_runs_project_id_manifest_id_run_manifests",
    )
)

run_scopes = table(
    "run_scopes", c("run_id", UUID), c("asset_id", UUID), c("snapshot_id", UUID, nullable=True),
    c("perspective", sa.Text, default="'source'"), c("provenance", JSONB, default="'{}'::jsonb"),
    run_scoped_parent=True,
)
project_fk(run_scopes, "run_id", "review_runs")
project_fk(run_scopes, "asset_id", "assets")
project_fk(run_scopes, "snapshot_id", "source_snapshots")

scope_artifacts = table("scope_artifacts", c("run_id", UUID), c("scope_id", UUID), c("artifact_version_id", UUID), c("role", sa.Text))
run_fk(scope_artifacts, "scope_id", "run_scopes")
project_fk(scope_artifacts, "artifact_version_id", "artifact_versions")
scope_artifacts.append_constraint(sa.UniqueConstraint("scope_id", "artifact_version_id"))

jobs = table(
    "jobs", c("run_id", UUID), c("state", sa.Text, default="'queued'"), c("lease_generation", sa.BigInteger, default="0"),
    c("lease_until", TS, nullable=True), c("heartbeat_at", TS, nullable=True), c("attempt", sa.Integer, default="1"),
    c("idempotency_key", sa.Text), c("leased_by", sa.Text, nullable=True), c("request_id", sa.Text, nullable=True),
    mutable=True,
)
project_fk(jobs, "run_id", "review_runs")
jobs.append_constraint(sa.UniqueConstraint("run_id", "idempotency_key"))
check(jobs, "state", _in("state", JOB_STATES))
check(jobs, "lease_generation_nonnegative", "lease_generation >= 0")
check(jobs, "attempt_positive", "attempt >= 1")
check(jobs, "lease_state", "(state = 'leased') = (lease_until IS NOT NULL)")
sa.Index("ix_jobs_run_id_state_lease_until", jobs.c.run_id, jobs.c.state, jobs.c.lease_until)
sa.Index("ix_jobs_state_lease_until", jobs.c.state, jobs.c.lease_until)

stage_runs = table(
    "stage_runs", c("run_id", UUID), c("stage_id", sa.Text), c("attempt", sa.Integer, default="1"),
    c("state", sa.Text, default="'queued'"), c("started_at", TS, nullable=True), c("ended_at", TS, nullable=True),
    c("reason", sa.Text, nullable=True), mutable=True, run_scoped_parent=True,
)
project_fk(stage_runs, "run_id", "review_runs")
stage_runs.append_constraint(sa.UniqueConstraint("project_id", "run_id", "stage_id", "attempt"))
check(stage_runs, "state", _in("state", STAGE_STATES))
check(stage_runs, "attempt_positive", "attempt >= 1")
check(stage_runs, "ordered_timestamps", "ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at")

agent_runs = table(
    "agent_runs", c("run_id", UUID), c("stage_run_id", UUID), c("profile_version", sa.Text), c("budget", JSONB),
    c("state", sa.Text, default="'queued'"), c("usage", JSONB, default="'{}'::jsonb"),
    # D5: the agent, the task key, a public reason code and the attempt's own start and end (TRX-05)
    c("agent_id", sa.Text, nullable=True), c("task_key", sa.Text, nullable=True),
    c("reason", sa.Text, nullable=True),
    c("started_at", sa.DateTime(timezone=True), nullable=True), c("ended_at", sa.DateTime(timezone=True), nullable=True),
    # D6: persisted activity — the stable unit an attempt belongs to, its attempt number and a terminal reason code
    c("unit_id", sa.Text, nullable=True), c("attempt", sa.Integer, default="1"),
    mutable=True, run_scoped_parent=True,
)
project_fk(agent_runs, "run_id", "review_runs")
run_fk(agent_runs, "stage_run_id", "stage_runs")
check(agent_runs, "state", _in("state", STAGE_STATES))
check(agent_runs, "agent_id", "agent_id IS NULL OR agent_id ~ '^AGT-[0-9]{3}$'")
check(agent_runs, "attempt_positive", "attempt >= 1")
# D5: an agent row always names its unit, so the unique index below guards it (migration 0016)
check(agent_runs, "agent_has_unit", "agent_id IS NULL OR unit_id IS NOT NULL")
# one row per (run, unit, attempt): a retried unit appends a new attempt instead of rewriting the old one
sa.Index("uq_agent_runs_run_id_unit_id_attempt", agent_runs.c.run_id, agent_runs.c.unit_id, agent_runs.c.attempt,
         unique=True, postgresql_where=sa.text("unit_id IS NOT NULL"))

tool_runs = table(
    "tool_runs", c("run_id", UUID), c("stage_run_id", UUID), c("tool_id", sa.Text), c("tool_version", sa.Text),
    c("config_digest", sa.Text), c("raw_output_ref", sa.Text, nullable=True), c("state", sa.Text, default="'queued'"),
    mutable=True, run_scoped_parent=True,
)
project_fk(tool_runs, "run_id", "review_runs")
run_fk(tool_runs, "stage_run_id", "stage_runs")
check(tool_runs, "state", _in("state", STAGE_STATES))

run_checkpoints = table(
    "run_checkpoints", c("run_id", UUID), c("stage_id", sa.Text), c("generation", sa.BigInteger), c("state_ref", sa.Text),
    # D6: small in-memory products of a committed unit a resuming attempt cannot recompute from tables alone
    c("payload", JSONB, nullable=True),
)
project_fk(run_checkpoints, "run_id", "review_runs")
run_checkpoints.append_constraint(sa.UniqueConstraint("run_id", "stage_id", "generation"))
check(run_checkpoints, "generation_nonnegative", "generation >= 0")

# --- observations, evidence, candidates, findings -------------------------------------------------
observations = table(
    "observations", c("run_id", UUID), c("scope_id", UUID), c("tool_run_id", UUID, nullable=True), c("kind", sa.Text),
    c("rule_id", sa.Text), c("locator", JSONB), c("normalized_payload", JSONB),
    # Provenance, written with the row (phase 5, step 0.1). The tool id and version are on ``tool_runs``; what a row
    # could not say before is which check it belongs to (only the rule id was stored, and the registry resolved the
    # check at read time), which rule version produced it, the identity a dependency advisory or a secret carries
    # (it used to live inside ``normalized_payload``), and a digest of the payload so an assertion can prove what it
    # rested on. Null on every row written before this column existed, and that is a real state: an old row's check
    # is the one the registry resolves for its rule today.
    c("capability_id", sa.Text, nullable=True), c("rule_version", sa.Text, nullable=True),
    c("identity", sa.Text, nullable=True), c("payload_digest", sa.Text, nullable=True),
    run_scoped_parent=True,
)
check(observations, "payload_digest_sha256", "payload_digest IS NULL OR payload_digest ~ '^[0-9a-f]{64}$'")
project_fk(observations, "run_id", "review_runs")
run_fk(observations, "scope_id", "run_scopes")
run_fk(observations, "tool_run_id", "tool_runs")

evidence = table(
    "evidence", c("run_id", UUID), c("scope_id", UUID), c("artifact_version_id", UUID), c("locator", JSONB),
    c("content_digest", sa.Text), c("redacted_ref", sa.Text, nullable=True), c("provenance", JSONB), c("source_kind", sa.Text),
    run_scoped_parent=True,
)
project_fk(evidence, "run_id", "review_runs")
run_fk(evidence, "scope_id", "run_scopes")
project_fk(evidence, "artifact_version_id", "artifact_versions")
check(evidence, "digest_sha256", "content_digest ~ '^[0-9a-f]{64}$'")

evidence_links = table("evidence_links", c("run_id", UUID), c("observation_id", UUID), c("evidence_id", UUID), c("relation", sa.Text))
run_fk(evidence_links, "observation_id", "observations")
run_fk(evidence_links, "evidence_id", "evidence")
evidence_links.append_constraint(sa.UniqueConstraint("observation_id", "evidence_id", "relation"))

candidates = table(
    "candidates", c("run_id", UUID), c("scope_id", UUID), c("weakness_id", sa.Text), c("origin", sa.Text),
    c("rationale", sa.Text), c("disposition", sa.Text, default="'open'"), mutable=True, run_scoped_parent=True,
)
project_fk(candidates, "run_id", "review_runs")
run_fk(candidates, "scope_id", "run_scopes")
check(candidates, "disposition", _in("disposition", CANDIDATE_DISPOSITIONS))

candidate_evidence = table("candidate_evidence", c("run_id", UUID), c("candidate_id", UUID), c("evidence_id", UUID), c("role", sa.Text))
run_fk(candidate_evidence, "candidate_id", "candidates")
run_fk(candidate_evidence, "evidence_id", "evidence")
candidate_evidence.append_constraint(sa.UniqueConstraint("candidate_id", "evidence_id"))

validation_decisions = table(
    "validation_decisions", c("run_id", UUID), c("candidate_id", UUID), c("method", sa.Text), c("policy_version", sa.Text),
    c("status", sa.Text), c("rationale", sa.Text), account_fk("reviewer_id", nullable=True),
    c("evidence_level", sa.Text, nullable=True), c("predicate_results", JSONB, nullable=True), c("contradictions", JSONB, nullable=True),
)
check(validation_decisions, "evidence_level", "evidence_level IS NULL OR evidence_level IN ('E0','E1','E2','E3','E4')")
run_fk(validation_decisions, "candidate_id", "candidates")
check(validation_decisions, "status", _in("status", VALIDATION_STATES))

findings = table(
    "findings", c("fingerprint_version", sa.Integer), c("fingerprint", sa.Text), c("weakness_id", sa.Text),
    c("remediation_state", sa.Text, default="'open'"),
    # What TraceX asserted about this finding when it was first published (phase 5, step 0.1): the CWE it named, the
    # severity the weakness record declared, and the remediation it offered. Recorded here rather than read from the
    # catalogue at display time, so a later edit to the concept cannot rewrite what an earlier report said (the same
    # reasoning as ``risk_assessments.exposure``, ADR-036). The state of an assertion is per run and stays on the
    # occurrence, where it already lives: a finding is re-asserted by every scan.
    c("cwe_id", sa.Text, nullable=True), c("severity", sa.Text, nullable=True),
    c("remediation", sa.Text, nullable=True), mutable=True,
)
check(findings, "severity", "severity IS NULL OR severity IN ('none', 'low', 'medium', 'high', 'critical')")
check(findings, "cwe_id_shape", "cwe_id IS NULL OR cwe_id ~ '^CWE-[0-9]{1,5}$'")
findings.append_constraint(sa.UniqueConstraint("project_id", "fingerprint_version", "fingerprint"))
check(findings, "remediation_state", _in("remediation_state", ("open",)))  # R4 adds dispositions
check(findings, "fingerprint_version_positive", "fingerprint_version >= 1")

# Owner override of one finding's priority (R1.2 C5, risk-policy-2). Append-only: a change or a removal is a new row, the
# newest row wins, and a NULL priority means "override removed". The reason is required, the actor is an account.
finding_overrides = table(
    "finding_overrides", c("finding_id", UUID), c("priority", sa.Text, nullable=True), c("reason", sa.Text),
    account_fk("actor_id"),
)
project_fk(finding_overrides, "finding_id", "findings")
check(finding_overrides, "priority", "priority IS NULL OR priority IN ('P0', 'P1', 'P2', 'P3', 'excluded')")
check(finding_overrides, "reason_len", "length(reason) BETWEEN 3 AND 500")

finding_occurrences = table(
    "finding_occurrences", c("finding_id", UUID), c("run_id", UUID), c("scope_id", UUID),
    c("validation_state", sa.Text), c("observation_state", sa.Text, default="'observed'"),
    # The typed evidence array (phase 5, step 0.1): one entry per observation behind this assertion, each naming the
    # observation, its tool and version, its rule and its locator. It is the shape the report reads instead of
    # re-joining observations at display time, and it is written in the publish transaction with the assertion it
    # belongs to. Null on an occurrence written before this column existed.
    c("observations", JSONB, nullable=True), run_scoped_parent=True,
)
check(finding_occurrences, "observations_is_array", "observations IS NULL OR jsonb_typeof(observations) = 'array'")
project_fk(finding_occurrences, "finding_id", "findings")
project_fk(finding_occurrences, "run_id", "review_runs")
run_fk(finding_occurrences, "scope_id", "run_scopes")
finding_occurrences.append_constraint(sa.UniqueConstraint("finding_id", "run_id", "scope_id"))
check(finding_occurrences, "validation_state", _in("validation_state", VALIDATION_STATES))
check(finding_occurrences, "observation_state", _in("observation_state", ("observed", "not_observed")))

finding_evidence = table("finding_evidence", c("run_id", UUID), c("occurrence_id", UUID), c("evidence_id", UUID), c("relation", sa.Text))
run_fk(finding_evidence, "occurrence_id", "finding_occurrences")
run_fk(finding_evidence, "evidence_id", "evidence")
finding_evidence.append_constraint(sa.UniqueConstraint("occurrence_id", "evidence_id", "relation"))

risk_assessments = table(
    "risk_assessments", c("occurrence_id", UUID), c("policy_version", sa.Text), c("score", sa.Numeric(3, 1), nullable=True),
    c("vector", sa.Text, nullable=True), c("cvss_version", sa.Text, nullable=True), c("severity", sa.Text),
    c("confidence", sa.Text), c("priority", sa.Text), c("rationale", sa.Text),
    # The asset declaration the assessment used, kept with it so a later change to the asset does not rewrite history
    # (ADR-036). Null on the assessments policy 2 wrote, which read neither.
    c("exposure", sa.Text, nullable=True), c("asset_criticality", sa.Text, nullable=True),
)
project_fk(risk_assessments, "occurrence_id", "finding_occurrences")
check(risk_assessments, "score_range", "score IS NULL OR (score >= 0 AND score <= 10)")
check(risk_assessments, "severity", _in("severity", ("none", "low", "medium", "high", "critical", "unassessed")))
check(risk_assessments, "priority", _in("priority", ("P0", "P1", "P2", "P3", "triage", "excluded")))
check(risk_assessments, "vector_needs_version", "(vector IS NULL) = (cvss_version IS NULL)")
check(risk_assessments, "exposure", "exposure IS NULL OR exposure IN ('unknown', 'internal', 'internet')")
check(risk_assessments, "asset_criticality",
      "asset_criticality IS NULL OR asset_criticality IN ('unknown', 'low', 'medium', 'high', 'critical')")
risk_assessments.append_constraint(sa.UniqueConstraint("occurrence_id", "policy_version"))

coverage_records = table(
    "coverage_records", c("run_id", UUID), c("scope_id", UUID), c("check_id", sa.Text), c("state", sa.Text),
    c("config_path", sa.Text, nullable=True),
    c("reason", sa.Text, nullable=True), c("eligible_count", sa.Integer, default="0"), c("reviewed_count", sa.Integer, default="0"),
)
project_fk(coverage_records, "run_id", "review_runs")
run_fk(coverage_records, "scope_id", "run_scopes")
coverage_records.append_constraint(sa.UniqueConstraint("run_id", "scope_id", "check_id"))
check(coverage_records, "state", _in("state", COVERAGE_STATES))
check(coverage_records, "counts_nonnegative", "eligible_count >= 0 AND reviewed_count >= 0")
check(coverage_records, "reviewed_within_eligible", "reviewed_count <= eligible_count")
check(coverage_records, "non_executed_has_reason", "state = 'executed' OR reason IS NOT NULL")

COVERAGE_ROW_STATES = ("executed", "failed", "skipped", "not_applicable")

#: One row per capability per target per run: what was actually run on what, and when it was not, why (phase 5, step
#: 0.1 creates it, step 0.3 fills it). ``coverage_records`` stays the report's per-check summary; this table is the
#: seam's own account, so a capability that ran on three lockfiles says so three times and a missing binary is a
#: ``failed`` row rather than a shorter list.
coverage_rows = table(
    "coverage_rows", c("run_id", UUID), c("scope_id", UUID), c("capability_id", sa.Text), c("target", sa.Text),
    c("state", sa.Text), c("reason_code", sa.Text, nullable=True), c("tool_id", sa.Text, nullable=True),
    c("tool_version", sa.Text, nullable=True), run_scoped_parent=True,
)
project_fk(coverage_rows, "run_id", "review_runs")
run_fk(coverage_rows, "scope_id", "run_scopes")
coverage_rows.append_constraint(sa.UniqueConstraint("run_id", "scope_id", "capability_id", "target"))
check(coverage_rows, "state", _in("state", COVERAGE_ROW_STATES))
check(coverage_rows, "reason_matches_state", "(state = 'executed') = (reason_code IS NULL)")
check(coverage_rows, "target_len", "length(target) BETWEEN 1 AND 512")
check(coverage_rows, "capability_len", "length(capability_id) BETWEEN 1 AND 128")
check(coverage_rows, "reason_code_len", "reason_code IS NULL OR length(reason_code) BETWEEN 1 AND 64")

cache_entries = table(
    "cache_entries", c("key_digest", sa.Text), c("output_ref", sa.Text), c("versions", JSONB), c("expires_at", TS),
)
cache_entries.append_constraint(sa.UniqueConstraint("project_id", "key_digest"))

project_memory = table(
    "project_memory", c("fact_ref", sa.Text), c("provenance", JSONB), c("expiry", TS, nullable=True),
    c("trust_state", sa.Text, default="'untrusted'"), mutable=True,
)
check(project_memory, "trust_state", _in("trust_state", ("untrusted", "verified", "quarantined")))

reports = table(
    "reports", c("run_id", UUID), c("schema_version", sa.Integer), c("projection_digest", sa.Text), c("payload_ref", sa.Text),
    c("report_date", sa.Date), c("ordinal", sa.Integer),
)
project_fk(reports, "run_id", "review_runs")
reports.append_constraint(sa.UniqueConstraint("run_id"))  # one terminal publication per run
#: The day a report was generated and its number within that day for its project: what its downloaded file is named
#: after. Stamped once in the publish transaction, never recomputed, so a saved file keeps its name.
reports.append_constraint(sa.UniqueConstraint("project_id", "report_date", "ordinal",
                                                name="uq_reports_project_date_ordinal"))
check(reports, "digest_sha256", "projection_digest ~ '^[0-9a-f]{64}$'")

exports = table("exports", c("report_id", UUID), c("format", sa.Text), c("object_ref", sa.Text), c("digest", sa.Text))
project_fk(exports, "report_id", "reports")
exports.append_constraint(sa.UniqueConstraint("report_id", "format"))
check(exports, "format", _in("format", ("json",)))  # PDF/SARIF added in R4

# --- telemetry and audit --------------------------------------------------------------------------
model_usage = table(
    "model_usage", c("run_id", UUID), c("agent_run_id", UUID), c("provider", sa.Text), c("model", sa.Text, nullable=True),
    c("status", sa.Text), c("error_code", sa.Text, nullable=True),
    c("tokens_in", sa.BigInteger), c("tokens_out", sa.BigInteger),
    c("charged_tokens", sa.BigInteger), c("cost", sa.Numeric(10, 4), nullable=True),
    c("duration_ms", sa.Integer), c("request_id", sa.Text),
)
run_fk(model_usage, "agent_run_id", "agent_runs")
check(model_usage, "tokens_nonnegative", "tokens_in >= 0 AND tokens_out >= 0")
check(model_usage, "charged_tokens_nonnegative", "charged_tokens >= 0")
check(model_usage, "cost_nonnegative", "cost IS NULL OR cost >= 0")
check(model_usage, "status", _in("status", ("completed", "error", "cancelled")))
check(model_usage, "duration_nonnegative", "duration_ms >= 0")

resource_usage = table(
    "resource_usage", c("run_id", UUID), c("task_id", sa.Text), c("cpu_ms", sa.BigInteger), c("elapsed_ms", sa.BigInteger),
    c("bytes", sa.BigInteger), c("tool_calls", sa.Integer, default="0"),
)
project_fk(resource_usage, "run_id", "review_runs")
check(resource_usage, "nonnegative", "cpu_ms >= 0 AND elapsed_ms >= 0 AND bytes >= 0 AND tool_calls >= 0")

# --- the review's model budget, in shared storage (round six) -------------------------------------
# One row per run carries the ceilings and what the review has spent so far, so the caps bind across
# processes; one row per dispatched attempt carries the reservation and the duplicate-request state.
review_budgets = table(
    "review_budgets", c("run_id", UUID), c("call_limit", sa.Integer), c("token_limit", sa.BigInteger),
    c("calls", sa.Integer, default="0"), c("charged_tokens", sa.BigInteger, default="0"),
    c("cost", sa.Numeric(10, 4), nullable=True), c("costed_calls", sa.Integer, default="0"),
    c("stopped", sa.Boolean, default="false"), mutable=True,
)
project_fk(review_budgets, "run_id", "review_runs")
review_budgets.append_constraint(sa.UniqueConstraint("project_id", "run_id"))
check(review_budgets, "limits_nonnegative", "call_limit >= 0 AND token_limit >= 0")
check(review_budgets, "spend_nonnegative", "calls >= 0 AND charged_tokens >= 0 AND costed_calls >= 0")
check(review_budgets, "cost_nonnegative", "cost IS NULL OR cost >= 0")

model_requests = table(
    "model_requests", c("run_id", UUID), c("request_id", UUID), c("attempt", sa.Integer, default="1"),
    c("state", sa.Text, default="'in_flight'"), c("open", sa.Boolean, default="false"),
    c("tokens", sa.BigInteger, default="0"), mutable=True,
)
project_fk(model_requests, "run_id", "review_runs")
check(model_requests, "state", _in("state", ("in_flight", "completed", "failed")))
check(model_requests, "tokens_nonnegative", "tokens >= 0")
check(model_requests, "attempt_positive", "attempt >= 1")
# At most one live attempt per logical request within one attempt of the review, in any process: this
# is the duplicate guard. A later attempt of the same run may dispatch the request again, because the
# attempt that owned it is gone; the charge it already made stays in review_budgets.
sa.Index(
    "uq_model_requests_live", model_requests.c.project_id, model_requests.c.run_id, model_requests.c.attempt,
    model_requests.c.request_id, unique=True, postgresql_where=sa.text("state IN ('in_flight','completed')"),
)

audit_events = sa.Table(
    "audit_events", metadata,
    _col_id(), sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
    sa.Column("actor_id", UUID, sa.ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True),
    c("event_type", sa.Text), c("target_id", sa.Text, nullable=True), c("request_id", sa.Text), c("outcome", sa.Text),
    c("policy_version", sa.Text, nullable=True),
    sa.Column("occurred_at", TS, nullable=False, server_default=sa.func.now()),
    sa.CheckConstraint(_in("outcome", ("allowed", "denied", "error")), name="outcome"),
)
sa.Index("ix_audit_events_project_id_occurred_at", audit_events.c.project_id, audit_events.c.occurred_at)

security_events = sa.Table(
    "security_events", metadata,
    _col_id(), sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
    c("type", sa.Text), c("safe_details", JSONB, default="'{}'::jsonb"), c("severity", sa.Text), _created(),
    sa.CheckConstraint(_in("severity", ("info", "low", "medium", "high", "critical")), name="severity"),
)

# --- code index (R1) ------------------------------------------------------------------------------
indexed_files = table(
    "indexed_files", c("snapshot_id", UUID), c("path", sa.Text), c("digest", sa.Text), c("language", sa.Text, nullable=True),
    c("parse_state", sa.Text, default="'pending'"), snapshot_scoped_parent=True,
)
project_fk(indexed_files, "snapshot_id", "source_snapshots")
indexed_files.append_constraint(sa.UniqueConstraint("snapshot_id", "path"))
check(indexed_files, "parse_state", _in("parse_state", ("pending", "parsed", "failed", "unsupported")))

indexed_symbols = table(
    "indexed_symbols", c("snapshot_id", UUID), c("file_id", UUID), c("name", sa.Text), c("kind", sa.Text), c("span", JSONB),
    snapshot_scoped_parent=True,
)
snapshot_fk(indexed_symbols, "file_id", "indexed_files")

code_edges = table(
    "code_edges", c("snapshot_id", UUID), c("source_id", UUID), c("target_id", UUID, nullable=True), c("relation", sa.Text),
    c("resolution_state", sa.Text, default="'resolved'"),
)
snapshot_fk(code_edges, "source_id", "indexed_symbols")
snapshot_fk(code_edges, "target_id", "indexed_symbols")
check(code_edges, "resolution_state", _in("resolution_state", ("resolved", "unresolved")))
check(code_edges, "unresolved_has_no_target", "(resolution_state = 'resolved') = (target_id IS NOT NULL)")

_index_foreign_keys()
