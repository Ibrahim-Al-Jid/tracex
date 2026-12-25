"""An internal policy document: stored as the bytes it arrived as, and never read for meaning (P6.1, storage).

The document is data. Nothing in this module parses it, walks it, resolves anything inside it, or decides what it says:
the bytes are pinned by their digest, written as an artifact version of kind ``policy``, and read back through the store
with that digest checked. What a review makes of the document is a separate piece of work in files this module does not
touch, and nothing here may be read as evidence that a policy has been understood.

The digest relationship is the interface: the digest recorded on the version is the SHA-256 of exactly the bytes that
were stored, so a reader that hashes what it read and compares gets the same value, and a stored version whose bytes do
not hash to its digest cannot be produced through this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Unprocessable
from tracex.core.ids import parse_id
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.intake import documents
from tracex.security import audit

#: The kind an artifact holding a policy carries.
POLICY_KIND = "policy"

#: The assets a policy may be stored against: the policy's own asset, and nothing else.
POLICY_ASSET_KINDS = ("policy",)


@dataclass(frozen=True)
class AcceptedPolicy:
    """A document that passed the checks, with the bytes and digest that will be stored."""

    body: bytes
    digest: str
    size_bytes: int


@dataclass(frozen=True)
class PolicyVersion:
    """One stored policy: which artifact version it became, and where its bytes live."""

    artifact_id: Any
    artifact_version_id: Any
    label: str
    digest: str
    size_bytes: int
    object_key: str
    object_version: str
    created_at: datetime | None = None


def accept(body: bytes, *, max_bytes: int) -> AcceptedPolicy:
    """Check a document and return it unchanged, or refuse it with the reason.

    Two checks and no parse: the size against the configured ceiling, and that there is something to store. A policy is
    not JSON to this module and has no references to walk, so nothing here reads it - the digest is taken over the bytes
    as they arrived, which is what makes the version's digest the digest of the stored object.
    """
    documents.refuse_over_limit(len(body), max_bytes)
    if not body:
        raise Unprocessable("A policy document is empty; there is nothing to store.")
    return AcceptedPolicy(body=body, digest=documents.sha256_digest(body), size_bytes=len(body))


def store(conn: Connection, *, store: ObjectStore, project_id: Any, asset_id: str, label: str,
          accepted: AcceptedPolicy, actor_id: Any) -> PolicyVersion:
    """Write an accepted policy as an artifact version of kind ``policy``.

    The key is content-addressed under the project's artifacts, so the same document accepted twice lands on the same key
    rather than growing a second copy, and the version row carries the digest of the accepted bytes.
    """
    if not label.strip():
        raise Unprocessable("A policy artifact needs a label.")
    asset = conn.execute(text("SELECT kind FROM assets WHERE id=:a AND project_id=:p"),
                         {"a": parse_id(asset_id), "p": project_id}).first() if parse_id(asset_id) else None
    if asset is None:
        raise Unprocessable("The asset does not exist in this project.")
    if asset.kind not in POLICY_ASSET_KINDS:
        raise Unprocessable(f"A policy is stored against an asset of kind {', '.join(POLICY_ASSET_KINDS)}, "
                            f"not {asset.kind}.")

    stored = store.put(f"projects/{project_id}/artifacts/{accepted.digest}", accepted.body)
    artifact_id = conn.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,:k,:l) RETURNING id"),
        {"p": project_id, "a": parse_id(asset_id), "k": POLICY_KIND, "l": label}).scalar_one()
    version = conn.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,provenance) "
             "VALUES (:p,:a,:k,:v,:d,:s,'{}'::jsonb) RETURNING id,created_at"),
        {"p": project_id, "a": artifact_id, "k": stored.key, "v": stored.version, "d": accepted.digest,
         "s": accepted.size_bytes}).first()
    if version is None:  # pragma: no cover - the insert either returns the row or raises
        raise Unprocessable("The policy version could not be written.")

    audit.record(conn, event_type="artifact.policy", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(version.id), policy_version="p6.1-storage")
    return PolicyVersion(artifact_id=artifact_id, artifact_version_id=version.id, label=label, digest=accepted.digest,
                         size_bytes=accepted.size_bytes, object_key=stored.key, object_version=stored.version,
                         created_at=version.created_at)


def read_back(conn: Connection, *, store: ObjectStore, project_id: Any, artifact_version_id: Any) -> bytes:
    """The stored bytes of one policy version, with the version's own digest checked on the way out.

    The check is the point: a reader of a policy compares what it read against the digest recorded here, so the pair has
    to hold for every version this module wrote. A version whose object no longer hashes to its digest raises rather
    than returning bytes that would make someone else's comparison meaningless.
    """
    row = conn.execute(
        text("SELECT object_key, object_version, digest FROM artifact_versions WHERE id=:v AND project_id=:p"),
        {"v": parse_id(artifact_version_id), "p": project_id}).first()
    if row is None:
        raise Unprocessable("The policy version does not exist in this project.")
    return store.get_verified(row.object_key, row.object_version, row.digest)
