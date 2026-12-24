"""An OpenAPI contract, accepted without rewriting and stored as the bytes it was accepted as (E1.2).

Two rules, and they are the whole of it. A contract is **validated without rewriting**: it is parsed to check that it is
JSON and that every reference stays inside the document, and the bytes that were parsed are the bytes that are stored -
no re-serialisation, no key sorting, no whitespace normalisation, no transcoding. And it is **pinned by the digest of
those accepted bytes**, so what is read back is what was accepted or a refusal, never a re-rendered document that happens
to mean the same thing.

That is why this module does not canonicalise: the JCS rule belongs to imported observations, whose record is a jsonb
value. A contract's record is its own bytes, so the digest is the digest of those bytes and nothing else.

The size limit is a parameter rather than a config read: `openapi_or_policy_bytes` is not in `configs/limits.json` until
the code that reads it lands (H-3), and this service is that code's first half. A caller passes the limit it is enforcing,
which is also what lets a test prove the refusal at a boundary it chose. The refusal quotes that identifier, so the day a
configured value arrives here is a day nothing a caller reads changes.

Nothing here is wired to a route. The streamed non-archive upload intent that would deliver a 5 MiB document is E1.2's
other half and is route-shaped; this is the storage and validation beneath it.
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

#: The kind an artifact holding a contract carries.
CONTRACT_KIND = "openapi"

#: The assets a contract may describe: the API itself, declared as a `url` asset (E1.1), or an `openapi` asset standing
#: for the contract's own identity. Anything else - a source tree, a policy - is not what a contract attaches to.
CONTRACT_ASSET_KINDS = ("url", "openapi")


@dataclass(frozen=True)
class AcceptedContract:
    """A document that passed the checks, with the bytes and digest that will be stored."""

    body: bytes
    digest: str
    size_bytes: int


@dataclass(frozen=True)
class ContractVersion:
    """One stored contract: which artifact version it became, and where its bytes live."""

    artifact_id: Any
    artifact_version_id: Any
    label: str
    digest: str
    size_bytes: int
    object_key: str
    object_version: str
    created_at: datetime | None = None


def accept(body: bytes, *, max_bytes: int) -> AcceptedContract:
    """Check a document and return it unchanged, or refuse it with the reason.

    The order is the promise: size first (on the bytes, before a parse), then JSON, then the references. Every check reads
    a copy; the returned ``body`` is the caller's own bytes, so a later step cannot accidentally store a re-serialisation.
    """
    document = documents.decode(body, max_bytes=max_bytes)
    documents.check_local_references_only(document)
    return AcceptedContract(body=body, digest=documents.sha256_digest(body), size_bytes=len(body))


def store(conn: Connection, *, store: ObjectStore, project_id: Any, asset_id: str, label: str,
          accepted: AcceptedContract, actor_id: Any) -> ContractVersion:
    """Write an accepted contract as an artifact version of kind ``openapi``.

    The key is content-addressed under the project's artifacts, so the same document accepted twice lands on the same key
    rather than growing a second copy, and the version row carries the digest of the accepted bytes.
    """
    if not label.strip():
        raise Unprocessable("A contract artifact needs a label.")
    asset = conn.execute(text("SELECT kind FROM assets WHERE id=:a AND project_id=:p"),
                         {"a": parse_id(asset_id), "p": project_id}).first() if parse_id(asset_id) else None
    if asset is None:
        raise Unprocessable("The asset does not exist in this project.")
    if asset.kind not in CONTRACT_ASSET_KINDS:
        raise Unprocessable(f"A contract attaches to an asset of kind {', '.join(CONTRACT_ASSET_KINDS)}, not {asset.kind}.")

    stored = store.put(f"projects/{project_id}/artifacts/{accepted.digest}", accepted.body)
    artifact_id = conn.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,:k,:l) RETURNING id"),
        {"p": project_id, "a": parse_id(asset_id), "k": CONTRACT_KIND, "l": label}).scalar_one()
    version = conn.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,provenance) "
             "VALUES (:p,:a,:k,:v,:d,:s,'{}'::jsonb) RETURNING id,created_at"),
        {"p": project_id, "a": artifact_id, "k": stored.key, "v": stored.version, "d": accepted.digest,
         "s": accepted.size_bytes}).first()
    if version is None:  # pragma: no cover - the insert either returns the row or raises
        raise Unprocessable("The contract version could not be written.")

    audit.record(conn, event_type="artifact.contract", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(version.id), policy_version="e1.2")
    return ContractVersion(artifact_id=artifact_id, artifact_version_id=version.id, label=label, digest=accepted.digest,
                           size_bytes=accepted.size_bytes, object_key=stored.key, object_version=stored.version,
                           created_at=version.created_at)


def read(conn: Connection, *, store: ObjectStore, project_id: Any, artifact_version_id: str) -> bytes:
    """The bytes of a stored contract version, verified against the digest the row holds.

    ``get_verified`` is the read: a store that returns something other than the bytes the digest names raises instead of
    handing back a document nobody stored, which is what makes "the same bytes come back" a property of the code.
    """
    vid = parse_id(artifact_version_id)
    row = conn.execute(
        text("SELECT v.object_key, v.object_version, v.digest FROM artifact_versions v "
             "JOIN artifacts a ON a.id = v.artifact_id AND a.project_id = v.project_id "
             "WHERE v.id=:v AND v.project_id=:p AND a.kind=:k"),
        {"v": vid, "p": project_id, "k": CONTRACT_KIND}).first() if vid else None
    if row is None:
        raise Unprocessable("No such contract version in this project.")
    return store.get_verified(str(row.object_key), str(row.object_version), str(row.digest))
