"""Physical R1 schema (SQLAlchemy Core). The source of truth for the schema as it is now; ``migrations/versions/``
is the source of truth for how a database reaches it, and ``0001_r1_core.py`` is the frozen baseline that chain
starts from, not a file to regenerate.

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
#: `unverified` is the eighth, and the only one a check never carries: it belongs to the coverage row a run writes for a
#: stored artifact link it could not confirm (ADR-057, H-2). The row's `check_id` carries the link prefix, so a reader that
#: counts checks skips it; the row is in the report's coverage records and not in its check counts.
COVERAGE_STATES = ("executed", "skipped", "unsupported", "not_applicable", "failed", "budget_limited",
                   "unclaimed", "unverified")
VALIDATION_STATES = ("validated", "needs_review", "rejected")
CANDIDATE_DISPOSITIONS = ("open", "validated", "needs_review", "rejected")
UPLOAD_STATES = ("pending", "finalized", "expired", "rejected")
PROJECT_STATES = ("active", "deleting", "deleted")
ACCOUNT_STATES = ("active", "disabled")
CRITICALITY = ("unknown", "low", "medium", "high", "critical")
# How an asset is reached, as its owner declares it (ADR-036). Code cannot confirm internet exposure, so the declaration is
# the only input, and the default is "unknown", which escalates nothing.
EXPOSURES = ("unknown", "internal", "internet")
#: What a project's source can be. ``source`` is a repository tree, the only kind the pipeline reads today; ``url``,
#: ``openapi`` and ``policy`` are the three the plan names for intake that has not been built, and they are in the
#: vocabulary so the database and the contract say the same thing rather than one of them promising what the other
#: forbids. A ``policy`` asset holds the owner's internal policy (P6.1); the route that creates one still lists three
#: kinds, so the fourth is reachable from the service and the database before it is reachable from the API.
ASSET_KINDS = ("source", "url", "openapi", "policy")

#: What an artifact version holds. ``zip`` and ``github`` are the source tree; ``openapi`` is a contract the owner
#: declared (E1.2) and ``policy`` is an internal policy (P6.1), and both are declared rather than observed.
ARTIFACT_KINDS = ("zip", "github", "openapi", "policy")

#: What a review may pin: the two kinds that hold a source tree. The other two are declared intake artifacts, and a
#: review that pinned one would spend an active-review slot and a scan rate-limit token to fail in the worker.
SOURCE_ARTIFACT_KINDS = ("zip", "github")

#: Whether a declared link between two artifact versions holds. ``verified`` means both sides exist and the digest on
#: each side matches the stored version; ``unverified`` is a link nobody checked, and it takes a coverage record rather
#: than a finding (P6.2); ``mismatch`` is a link whose recorded digest disagrees with the stored version.
#: The canonical forms a content digest can be taken over. JCS (RFC 8785) is the only one today: it fixes key order and
#: number form, so the digest does not depend on how a database or a client happened to serialise the JSON.
DIGEST_SERIALIZATIONS = ("jcs-rfc8785-v1",)

LINK_STATES = ("verified", "unverified", "mismatch")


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
check(assets, "kind", _in("kind", ASSET_KINDS))

artifacts = table("artifacts", c("asset_id", UUID), c("kind", sa.Text), c("label", sa.Text))
project_fk(artifacts, "asset_id", "assets")
check(artifacts, "kind", _in("kind", ARTIFACT_KINDS))

# `seq` is what "the newest version" means: two versions written in one transaction share `created_at`, and the scan
# that pins one used to break the tie on a random id, which made "newest" a coin flip between them (ERR-12). The comment
# stays above the declaration rather than inside it: the schema readers in the tests parse the table name straight after
# ``table(``, and a comment in between hides the table from them.
artifact_versions = table(
    "artifact_versions", c("artifact_id", UUID), c("object_key", sa.Text), c("object_version", sa.Text),
    c("digest", sa.Text), c("size_bytes", sa.BigInteger), c("provenance", JSONB, default="'{}'::jsonb"),
    sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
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

# A declared link between two artifact versions (P6.2). It is the owner's statement that a contract describes the
# service whose source was uploaded, and it is verified rather than trusted: both sides have to exist in the same
# project, and each recorded digest has to be the digest of the version it names. A link nobody could verify keeps its
# row with state ``unverified`` and takes a coverage record, because the alternative - dropping it - hides a declaration
# the report is supposed to show.
#
# Direction is not symmetric and the pair is not ordered by anything else, so the unique key is the ordered pair: a link
# from A to B and one from B to A are two statements, and each may hold or fail on its own.
artifact_links = table(
    "artifact_links", c("left_artifact_version_id", UUID), c("right_artifact_version_id", UUID),
    c("left_digest", sa.Text), c("right_digest", sa.Text), c("state", sa.Text),
    c("relation", sa.Text, default="'references'"),
    c("reason", sa.Text, nullable=True), mutable=True,
)
project_fk(artifact_links, "left_artifact_version_id", "artifact_versions")
project_fk(artifact_links, "right_artifact_version_id", "artifact_versions")
# One row per ordered pair, and re-verification replaces it: the state column is what changes, so the row carries the
# verdict of the last check rather than a history of checks nobody reads. The history of who checked what is in
# ``audit_events``, which is where the actor lives (decided 21 December 2026, H-1).
artifact_links.append_constraint(
    sa.UniqueConstraint("project_id", "left_artifact_version_id", "right_artifact_version_id",
                        name="uq_artifact_links_project_left_right"))
check(artifact_links, "state", _in("state", LINK_STATES))
#: The one relation a link may declare today. A second one (``covers``, ``supersedes``) is a new decision, not a value
#: added to a check, because the report has to say what a link means before a screen can show it.
LINK_RELATIONS = ("references",)
check(artifact_links, "relation", _in("relation", LINK_RELATIONS))
check(artifact_links, "ends_differ", "left_artifact_version_id <> right_artifact_version_id")
check(artifact_links, "left_digest_sha256", "left_digest ~ '^[0-9a-f]{64}$'")
check(artifact_links, "right_digest_sha256", "right_digest ~ '^[0-9a-f]{64}$'")
# An unverified link says why it could not be checked; a verified one has nothing to explain.
check(artifact_links, "reason_when_unverified",
      "(state = 'verified' AND reason IS NULL) OR (state <> 'verified' AND length(btrim(reason)) > 0)")

upload_intents = table(
    "upload_intents", c("asset_id", UUID), account_fk("created_by"), c("artifact_kind", sa.Text), c("object_key", sa.Text),
    # The version the put produced, once there is one. The key and the version are two values; they used to be packed
    # into one string with an "@" between them, which made "has the put happened" a substring search on a path and left
    # the two readers splitting it differently (IMP-52). NULL means no version yet, which is how every intent is created.
    # Rows written before the split were moved into this column by 0045; the readers still accept a packed key so a row
    # written in the window between the two is read the same way.
    c("object_version", sa.Text, nullable=True),
    c("expected_digest", sa.Text), c("expected_size", sa.BigInteger), c("expires_at", TS),
    c("state", sa.Text, default="'pending'"), c("reuse_object_key", sa.Text, nullable=True),
    c("reuse_object_version", sa.Text, nullable=True), mutable=True,
)
project_fk(upload_intents, "asset_id", "assets")
# One intent per stored object, which is the key and the version together. NULLS NOT DISTINCT because two intents that
# have not stored anything yet both carry a null version for one key, and those are the same object: without it the
# constraint would let a second pending intent claim a key a pending intent already holds.
upload_intents.append_constraint(
    sa.UniqueConstraint("object_key", "object_version", name="uq_upload_intents_object_key_object_version",
                        postgresql_nulls_not_distinct=True))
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
    c("config_digest", sa.Text), c("raw_output_ref", sa.Text, nullable=True),
    # The SHA-256 of the exact bytes behind ``raw_output_ref``, so a read of a tool's own output is checked against what
    # was stored instead of against the 16-hex prefix in the version name, which reads as a digest and is not one
    # (ERR-18). The archive, the snapshot, the evidence and the export rows each carry their digest; this is the tool
    # run's. Null is a real state and not a mismatch: a row written before the column existed has no full digest to
    # fill it from, and a run whose output was never stored has nothing to digest, so a reader treats null as
    # unverified and only a present digest can disagree.
    c("output_digest", sa.Text, nullable=True),
    # The digest of the tool's whole output *before* the record is scrubbed and cut at the byte limit, which is a
    # different value from ``output_digest`` and must never be derived from it: one proves what was stored, the other
    # proves what the tool said (IMP-21). Null means not measured. Keeping only the digest is the point - a disputed
    # finding can be answered without retaining the unredacted text, which is thrown away.
    c("untruncated_output_digest", sa.Text, nullable=True),
    c("state", sa.Text, default="'queued'"),
    mutable=True, run_scoped_parent=True,
)
project_fk(tool_runs, "run_id", "review_runs")
run_fk(tool_runs, "stage_run_id", "stage_runs")
check(tool_runs, "state", _in("state", STAGE_STATES))
check(tool_runs, "output_digest_sha256", "output_digest ~ '^[0-9a-f]{64}$'")
check(tool_runs, "untruncated_output_digest_sha256", "untruncated_output_digest ~ '^[0-9a-f]{64}$'")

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
    # Two columns, and only two (detection catalogue, step 0.1). ``capability_id`` because the check travelled only in the
    # in-memory run and a reader could not get from a row to the capability that ships its rule: the registry resolves
    # rule to check, which is a lookup in code rather than a join in SQL. ``rule_fingerprint`` because an engine's rule
    # edit has to be visible on the row it changed and an alias collapse has to survive it; it is the digest of the rule
    # as it was when the observation was made. Everything else an observation might want to say - the tool and its
    # version, the rule pack, the payload itself - is already on ``tool_runs`` or in ``normalized_payload``.
    # Null on every row written before this migration, and that is a real state: an old row's check is the one the
    # registry resolves for its rule today.
    c("capability_id", sa.Text, nullable=True), c("rule_fingerprint", sa.Text, nullable=True),
    run_scoped_parent=True,
)
project_fk(observations, "run_id", "review_runs")
run_fk(observations, "scope_id", "run_scopes")
run_fk(observations, "tool_run_id", "tool_runs")

# An imported observation is what the owner says about their environment, not what a run found (ADR-056). It has no
# run, no scope and no tool run, so it is its own table rather than a row of ``observations`` behind a flag: the
# run-scoped keys above would carry a null ``run_id`` for every row of it, and the readers that join through those keys
# would quietly drop it.
#
# ``captured_at`` is required and never defaulted: an import with no capture time is rejected, because a record with no
# time cannot be called stale and the report has to say which declarations are older than the source it read.
# Re-importing the same export is a conflict on (project_id, asset_id, source, captured_at) rather than a second row
# (decided 21 December 2026, H-1). There is no ``imported_by``: the actor of an import is in ``audit_events``, which is
# the one place this project records who did a thing.
imported_observations = table(
    "imported_observations", c("asset_id", UUID), c("artifact_version_id", UUID, nullable=True),
    c("source", sa.Text), c("captured_at", TS), c("environment", sa.Text),
    c("content", JSONB), c("content_digest", sa.Text),
    # Which canonical form the digest was taken over. The digest of a JSON document depends on how it was serialised, so a
    # row that records a digest without saying how it was computed cannot be re-checked the day the rule changes. No
    # default: the intake writes the value it used, and a row that does not say is refused rather than assumed.
    c("content_digest_serialization", sa.Text),
    c("content_bytes", sa.BigInteger), c("record_count", sa.Integer),
)
project_fk(imported_observations, "asset_id", "assets")
project_fk(imported_observations, "artifact_version_id", "artifact_versions")
imported_observations.append_constraint(
    sa.UniqueConstraint("project_id", "asset_id", "source", "captured_at",
                        name="uq_imported_observations_project_asset_source_captured_at"))
check(imported_observations, "digest_sha256", "content_digest ~ '^[0-9a-f]{64}$'")
check(imported_observations, "content_digest_serialization",
      _in("content_digest_serialization", DIGEST_SERIALIZATIONS))
check(imported_observations, "source_len", "length(btrim(source)) BETWEEN 1 AND 200")
check(imported_observations, "environment_len", "length(btrim(environment)) BETWEEN 1 AND 100")
# The ceiling the configured limits have to stay under. The endpoint limits decided on 21 December 2026 are 10 MiB and
# 10000 records for an imported observation, and 5 MiB for an OpenAPI contract or a policy, measured on the encoded bytes
# that are stored - the same bytes the digest covers. The configured values live in ``configs/limits.json``
# (handoff H-3). The database bound is the backstop, not the setting: the service refuses first and says the value
# it refused, and a row that reaches here past a broken service still cannot be larger than this.
# The obligation that follows is on the limits file, which is not this module's: an import ceiling above 16 MiB or above
# 10000 records would be refused by the database, so the configured value has to be at or below these two.
check(imported_observations, "content_bytes_range", "content_bytes BETWEEN 1 AND 16777216")
check(imported_observations, "record_count_range", "record_count BETWEEN 0 AND 10000")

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
)
# The CWE, the declared severity and the remediation are not columns here. All three are the weakness record's, read
# through ``weakness_id``, and the per-run assessed severity is ``risk_assessments.severity``: a copy on the finding
# would be a second answer to a question the catalogue and the assessment already answer (detection catalogue, step 0.1).
findings.append_constraint(sa.UniqueConstraint("project_id", "fingerprint_version", "fingerprint"))
check(findings, "fingerprint_version_positive", "fingerprint_version >= 1")

# What the owner decided about a finding: false positive, accepted risk, fixed, or open again. Append-only, so every
# change keeps its actor, its reason and its time; the newest row is the one in force. `expires_at` is only meaningful
# for accepted risk, and an accepted risk whose expiry has passed reads as open without anyone writing a row for it.
# `cause` separates the owner's decision from the run that found the finding again after it was marked fixed.
finding_dispositions = table(
    # `seq` is what "the newest decision" means: two decisions written in one transaction share `created_at`, and an
    # order that falls back to a random id would make which one is in force a coin flip.
    "finding_dispositions", c("finding_id", UUID), c("state", sa.Text), c("reason", sa.Text),
    c("expires_at", TS, nullable=True), account_fk("actor_id", nullable=True), c("cause", sa.Text, default="'owner'"),
    sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
)
project_fk(finding_dispositions, "finding_id", "findings")
check(finding_dispositions, "state", _in("state", ("open", "false_positive", "accepted_risk", "fixed")))
check(finding_dispositions, "cause", _in("cause", ("owner", "regressed")))
check(finding_dispositions, "reason_len", "length(reason) BETWEEN 3 AND 500")
check(finding_dispositions, "expiry_only_for_accepted_risk", "expires_at IS NULL OR state = 'accepted_risk'")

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
    c("validation_state", sa.Text), c("observation_state", sa.Text, default="'observed'"), run_scoped_parent=True,
)
# The evidence behind an occurrence is rows in ``finding_evidence``, with the provenance the publish step wrote. An
# array of the same entries on the occurrence would be a copy that can drift from the rows it copies.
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
    # What "the newest assessment" means. created_at is the transaction timestamp, so two assessments written in one
    # transaction tie to the microsecond and the id tie-break was a random UUID, which made the newest a coin flip
    # (IMP-53, UNC-07). `seq` is monotonic, the same answer ERR-12 gave artifact_versions and finding_dispositions uses.
    sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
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
    # What the check was pointed at (detection catalogue, step 0.3). A tree scanner is pointed at the snapshot and writes ``.``; a
    # lockfile reader is pointed at each lockfile and writes one row for each, which is the only way a run that read
    # three lockfiles can say which of them it did not read. The key includes it, so one check per target is one row.
    c("target", sa.Text, default="'.'"),
    c("reason", sa.Text, nullable=True), c("eligible_count", sa.Integer, default="0"), c("reviewed_count", sa.Integer, default="0"),
)
project_fk(coverage_records, "run_id", "review_runs")
run_fk(coverage_records, "scope_id", "run_scopes")
coverage_records.append_constraint(sa.UniqueConstraint("run_id", "scope_id", "check_id", "target"))
check(coverage_records, "target_len", "length(target) BETWEEN 1 AND 512")
check(coverage_records, "state", _in("state", COVERAGE_STATES))
check(coverage_records, "counts_nonnegative", "eligible_count >= 0 AND reviewed_count >= 0")
check(coverage_records, "reviewed_within_eligible", "reviewed_count <= eligible_count")
check(coverage_records, "non_executed_has_reason", "state = 'executed' OR reason IS NOT NULL")

pending_object_deletions = sa.Table(
    "pending_object_deletions", metadata,
    sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="RESTRICT"), primary_key=True),
    sa.Column("object_ref", sa.Text, primary_key=True),
    c("kind", sa.Text),
    c("queued_at", TS, default="now()"),
    c("last_attempt_at", TS, default="now()"),
    sa.Index("ix_pending_object_deletions_kind_attempt", "kind", "last_attempt_at"),
)

cache_entries = table(
    "cache_entries", c("key_digest", sa.Text), c("output_ref", sa.Text), c("versions", JSONB), c("expires_at", TS),
)
cache_entries.append_constraint(sa.UniqueConstraint("project_id", "key_digest"))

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

exports = table("exports", c("report_id", UUID), c("format", sa.Text), c("object_ref", sa.Text), c("digest", sa.Text),
                account_fk("actor_id"))
project_fk(exports, "report_id", "reports")
exports.append_constraint(sa.UniqueConstraint("report_id", "format"))
#: The formats an export row can record. ``sarif`` is the third: the stored report rendered for a repository's code
#: scanning (S1.1), recorded like the other two so a download can be matched against what was served.
EXPORT_FORMATS = ("json", "pdf", "sarif")
check(exports, "format", _in("format", EXPORT_FORMATS))

#: The record of the one-time finding re-key (migration 0044, ERR-17): the old fingerprint each finding had and the new
#: key it was given. It exists so the re-key can be undone, and so a collision - two findings that would take one key -
#: is visible as data rather than as a log line nobody kept. Null new_fingerprint means the row could not be placed and
#: kept its own key. Nothing writes it after the migration.
#:
#: A finding that is deleted leaves its row here (decided in #356). The row can only restore that finding's key, so
#: deleting it would preserve nothing and would lose the record of what the re-key did; a downgrade over a row whose
#: finding is gone updates no row, raises nothing and never re-creates the finding. The project purge is the one thing
#: that removes these rows, and it removes them with the project, which is where retention ends.
finding_rekey_0044 = sa.Table(
    "finding_rekey_0044", metadata,
    sa.Column("finding_id", UUID, primary_key=True),
    sa.Column("project_id", UUID, nullable=False),
    sa.Column("old_fingerprint", sa.Text, nullable=False),
    sa.Column("new_fingerprint", sa.Text, nullable=True),
)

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

# --- code index (R1) ------------------------------------------------------------------------------
indexed_files = table(
    "indexed_files", c("snapshot_id", UUID), c("path", sa.Text), c("digest", sa.Text), c("language", sa.Text, nullable=True),
    c("parse_state", sa.Text, default="'pending'"), snapshot_scoped_parent=True,
)
project_fk(indexed_files, "snapshot_id", "source_snapshots")
indexed_files.append_constraint(sa.UniqueConstraint("snapshot_id", "path"))
check(indexed_files, "parse_state", _in("parse_state", ("pending", "parsed", "failed", "unsupported")))


_index_foreign_keys()
