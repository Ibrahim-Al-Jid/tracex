"""The upload domain: an intent to upload one archive, the bytes behind it, and finalizing it into an artifact.

The route module above this one owns HTTP: it resolves the principal and the project, reads the body as it arrives,
plays back an idempotent retry and turns these values into response models. What an intent allows, when a rejected
archive closes it, and what a finalized artifact is live here.

Every function writes inside the caller's transaction. Nothing opens one of its own and nothing commits, with one
deliberate exception: a rejected archive is closed in the same transaction as the check that rejected it, and the
error asks the request transaction to commit (``CommitOnError``) instead of rolling back. That is why the order below
matters. The stored bytes are read and checked before any artifact row is written: a rejection that commits must not
leave behind a row describing an archive nobody validated.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import (
    CommitOnError,
    Conflict,
    NotFound,
    PayloadTooLarge,
    Unavailable,
    Unprocessable,
)
from tracex.core.ids import new_id, parse_id
from tracex.core.limits import Limits
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.infrastructure.storage.objects import (
    ObjectDigestMismatch,
    ObjectStore,
    ObjectStoreError,
    ObjectUnavailable,
)
from tracex.modules.ingestion.spool import SpooledBody
from tracex.modules.ingestion.validators.archive import SIZE_LIMIT_CODES, ArchiveRejected, validate_zip


@dataclass(frozen=True)
class UploadIntent:
    """One upload intent as the domain sees it."""

    intent_id: Any
    project_id: Any
    asset_id: Any
    state: str
    object_key: str
    object_version: str | None
    reuse_object_key: str | None
    reuse_object_version: str | None
    expected_digest: str
    expected_size: int
    expires_at: datetime


@dataclass(frozen=True)
class ArtifactVersion:
    """One version of one artifact, as a list of them shows it."""

    artifact_id: Any
    asset_id: Any
    kind: str
    label: str
    version_id: Any
    digest: str
    size_bytes: int
    created_at: datetime


@dataclass(frozen=True)
class FinalizedArtifact:
    """What finalizing produced: the artifact, its first version, and whether the bytes were already held."""

    artifact_id: Any
    artifact_version_id: Any
    reused: bool


class RejectedArchive(Unprocessable, CommitOnError):
    """422 that must still commit the intent's new state."""


class RejectedArchiveTooLarge(PayloadTooLarge, CommitOnError):
    """413 for an archive over one of the size limits, which is the same condition the intent creation refuses."""


#: One page of artifact versions, oldest first by creation time and then version id: the listing's original order.
_OLDEST_FIRST_PAGE = (
    "SELECT a.id AS artifact_id, a.asset_id, a.kind, a.label, v.id AS version_id, v.digest, v.size_bytes, v.created_at "
    "FROM artifacts a JOIN artifact_versions v ON v.project_id=a.project_id AND v.artifact_id=a.id "
    "WHERE a.project_id=:p AND (CAST(:asset AS uuid) IS NULL OR a.asset_id=CAST(:asset AS uuid)) "
    "AND (CAST(:kind AS text) IS NULL OR a.kind=CAST(:kind AS text)) "
    "AND (CAST(:ts AS timestamptz) IS NULL OR (v.created_at, v.id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
    "ORDER BY v.created_at, v.id LIMIT :l"
)

#: The same page from the other end: the exact mirror of the order above, keyset predicate included, so a tie on the
#: timestamp is broken by the version id in both directions rather than by whatever the database returns (IMP-48).
_NEWEST_FIRST_PAGE = (
    "SELECT a.id AS artifact_id, a.asset_id, a.kind, a.label, v.id AS version_id, v.digest, v.size_bytes, v.created_at "
    "FROM artifacts a JOIN artifact_versions v ON v.project_id=a.project_id AND v.artifact_id=a.id "
    "WHERE a.project_id=:p AND (CAST(:asset AS uuid) IS NULL OR a.asset_id=CAST(:asset AS uuid)) "
    "AND (CAST(:kind AS text) IS NULL OR a.kind=CAST(:kind AS text)) "
    "AND (CAST(:ts AS timestamptz) IS NULL OR (v.created_at, v.id) < (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
    "ORDER BY v.created_at DESC, v.id DESC LIMIT :l"
)


def page_artifacts(conn: Connection, *, project_id: Any, size: int, cursor: str | None, secret: bytes,
                   newest_first: bool = False, kind: str | None = None,
                   asset_id: object = None) -> tuple[list[ArtifactVersion], str | None]:
    """One page of a project's artifact versions, with the cursor that continues it.

    Oldest first by ``(created_at, version id)``, which is the order this listing has always had. ``newest_first``
    asks for the same rows from the other end: the order is the exact mirror, ``created_at DESC, id DESC``, and the
    keyset predicate flips with it, so a tie on the timestamp is broken by the version id in both directions rather
    than by whatever the database returns (IMP-48). The two orders have their own cursor scopes, because a cursor
    carries the sort key of the last row it saw and would otherwise be replayable in the other direction.
    """
    scope = (f"artifacts:{project_id}" + (":newest" if newest_first else "")
             + (f":asset={asset_id}" if asset_id else "") + (f":kind={kind}" if kind else ""))
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text(_NEWEST_FIRST_PAGE if newest_first else _OLDEST_FIRST_PAGE),
        {"p": project_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None, "asset": asset_id, "kind": kind}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.version_id)])
    return [ArtifactVersion(artifact_id=r.artifact_id, asset_id=r.asset_id, kind=r.kind, label=r.label, version_id=r.version_id,
                            digest=r.digest, size_bytes=r.size_bytes, created_at=r.created_at)
            for r in found.rows], found.next_cursor


def as_intent(row: Any) -> UploadIntent:
    return UploadIntent(intent_id=row.id, project_id=row.project_id, asset_id=row.asset_id, state=row.state,
                        object_key=row.object_key, object_version=getattr(row, "object_version", None),
                        reuse_object_key=row.reuse_object_key,
                        reuse_object_version=row.reuse_object_version, expected_digest=row.expected_digest,
                        expected_size=row.expected_size, expires_at=row.expires_at)


@dataclass(frozen=True)
class StoredRef:
    """The key and version an intent names, whichever shape the row is in."""

    key: str
    version: str | None


def stored_ref(object_key: str, object_version: str | None) -> StoredRef:
    """The stored object an intent row names, read from either shape the table can be in (IMP-52).

    Two shapes are live at once, on purpose. The rows this code writes carry a plain key and the version in the column,
    which is what 0045 moved every older row to; a row written before that migration carries the version packed into the
    key as ``key@version`` with a null column. Every reader accepts both, and the column wins when it is set, which is
    the precedence the migration's split applies too.

    The key is taken from the text before any ``@`` in every case. A row can carry both while a deployment is halfway
    through the change, because the writer that packed the key never wrote the column and the writer that writes the
    column does not pack: whichever of the two wrote last, the key half of the string is the key.
    """
    key, separator, packed = object_key.partition("@")
    version = object_version if object_version is not None else (packed if separator else None)
    return StoredRef(key, version)


def has_stored_bytes(intent: UploadIntent) -> bool:
    """True when this intent already names bytes in the store, whether it wrote them or reuses another artifact's.

    An intent that wrote its own bytes names a version, in whichever of the two shapes the row is in (ADR-028's reuse
    path sets ``reuse_object_key`` instead). Both mean the bytes are there: an upload that already landed writes
    nothing on a retry, and the route answers that retry without reading the body again (IMP-44).
    """
    own = stored_ref(intent.object_key, intent.object_version)
    return intent.reuse_object_key is not None or own.version is not None


def find_intent(conn: Connection, *, project_id: Any, intent_id: str) -> UploadIntent:
    """The intent a project holds under that id, locked for the rest of the transaction.

    An intent is never usable from another project: an id that belongs elsewhere is not found.
    """
    iid = parse_id(intent_id)
    row = conn.execute(text("SELECT * FROM upload_intents WHERE id=:i AND project_id=:p FOR UPDATE"),
                       {"i": iid, "p": project_id}).first() if iid else None
    if row is None:
        raise NotFound()
    return as_intent(row)


def create(conn: Connection, *, project_id: Any, asset_id: Any, created_by: Any, expected_size: int,
           expected_digest: str, now: datetime, limits: Limits) -> UploadIntent:
    """Open an intent for one archive, refusing a declared size the archive limit could never accept."""
    if expected_size > limits.zip_max_compressed_bytes:
        raise PayloadTooLarge("Archive exceeds the upload size limit.")
    iid = new_id()
    object_key = f"projects/{project_id}/uploads/{iid}.zip"
    expires_at = now + timedelta(seconds=limits.temp_upload_ttl_seconds)
    conn.execute(
        text("INSERT INTO upload_intents(id,project_id,asset_id,created_by,artifact_kind,object_key,"
             "expected_digest,expected_size,expires_at) VALUES (:i,:p,:a,:c,'zip',:k,:d,:s,:e)"),
        {"i": iid, "p": project_id, "a": asset_id, "c": created_by, "k": object_key, "d": expected_digest,
         "s": expected_size, "e": expires_at})
    return UploadIntent(intent_id=iid, project_id=project_id, asset_id=asset_id, state="pending",
                        object_key=object_key, object_version=None,
                        reuse_object_key=None, reuse_object_version=None,
                        expected_digest=expected_digest, expected_size=expected_size, expires_at=expires_at)


def store_content(conn: Connection, *, intent: UploadIntent, body: SpooledBody, store: ObjectStore,
                  now: datetime, split_writes: bool = False) -> bool:
    """Keep the bytes an intent declared, and say whether this call wrote them.

    A retry of an upload that already landed writes nothing and answers the same: the bytes are immutable once stored.
    Bytes this project already holds are reused instead of written again, because the digest identifies the content
    and the stored version is immutable, so one copy serves every artifact with those bytes (ADR-028). The lookup is
    project-scoped: bytes never cross a project boundary.

    ``split_writes`` says which row shape this call writes, and it is the caller's decision, not a global read: off, the
    version is packed into the key exactly as every deployment writes it today; on, the key and the version are stored
    as the two values they are (IMP-52). Turning it on is a rollout step, gated outside this code.
    """
    if intent.state != "pending" or intent.expires_at <= now:
        raise Conflict("Upload intent is not open.")
    if body.size != intent.expected_size or body.digest != intent.expected_digest:
        raise Unprocessable("Upload does not match the declared size and digest.")
    if has_stored_bytes(intent):
        return False
    existing = conn.execute(
        text("SELECT object_key, object_version FROM artifact_versions "
             "WHERE project_id=:p AND digest=:d ORDER BY created_at, id LIMIT 1"),
        {"p": intent.project_id, "d": intent.expected_digest}).first()
    if existing is not None:
        conn.execute(
            text("UPDATE upload_intents SET reuse_object_key=:k, reuse_object_version=:v, updated_at=:n WHERE id=:i"),
            {"k": existing.object_key, "v": existing.object_version, "n": now, "i": intent.intent_id})
        return False
    key = stored_ref(intent.object_key, intent.object_version).key
    try:
        stored_object = store.put_stream(key, body.file)
    except ObjectUnavailable as exc:
        # The store refused the call or could not be reached. Nothing was written and nothing is wrong with the
        # upload: the intent stays open and the same bytes can be sent again, which a 422 would have forbidden.
        raise Unavailable("The object store could not be reached. Try the upload again.") from exc
    except ObjectStoreError as exc:
        raise Unprocessable("Object could not be stored.") from exc
    if split_writes:
        conn.execute(text("UPDATE upload_intents SET object_key=:k, object_version=:v, updated_at=:n WHERE id=:i"),
                     {"k": key, "v": stored_object.version, "n": now, "i": intent.intent_id})
    else:
        conn.execute(text("UPDATE upload_intents SET object_key=:k, updated_at=:n WHERE id=:i"),
                     {"k": f"{key}@{stored_object.version}", "n": now, "i": intent.intent_id})
    return True


def finalize(conn: Connection, *, intent: UploadIntent, store: ObjectStore, limits: Limits, now: datetime,
             deny: Callable[..., None], account_id: Any) -> FinalizedArtifact:
    """Turn a stored upload into an artifact, or close the intent as rejected.

    The order is the point. The stored bytes are read with the digest the intent declared, so a substituted or damaged
    object is refused by the store rather than analysed (``get_verified``, ERR-18), and the archive is validated before
    the artifact rows are written, so a rejection that commits (``CommitOnError``) leaves the intent closed and no
    artifact behind. Digest pinning means the bytes that get reviewed are the stored ones, never the digest the intent
    declared (REQ-003; Blueprint 06, upload version race).
    """
    if intent.state != "pending" or intent.expires_at <= now:
        raise Conflict("Upload intent is not open.")  # a finalized intent can never be reused

    def reject(code: str) -> RejectedArchive | RejectedArchiveTooLarge:
        """Close the intent as rejected. The bytes are not deleted here, and that is deliberate.

        The rejection commits in the request's own transaction (``CommitOnError``), and an object deletion is not part
        of a transaction: it cannot be rolled back. Deleting first would leave a committed rejection with the bytes
        gone and no record of why, and deleting here would lose the bytes if anything after it failed. The maintenance
        pass reclaims them after this commit, which is the same order every other byte deletion follows (ERR-25,
        ERR-05).
        """
        deny("upload.reject", account_id, f"{intent.intent_id}:{code}")
        conn.execute(text("UPDATE upload_intents SET state='rejected', updated_at=:n WHERE id=:i"),
                     {"n": now, "i": intent.intent_id})
        if code in SIZE_LIMIT_CODES:
            return RejectedArchiveTooLarge(f"Archive rejected: {code}")
        # A content problem is not a size limit: 422 with the code the status vocabulary already uses, so a client
        # can branch on the reason instead of parsing the message.
        return RejectedArchive(f"Archive rejected: {code}", code="archive_rejected")

    if intent.reuse_object_key is not None:
        reused = True
        key = intent.reuse_object_key
        version = intent.reuse_object_version
    else:
        reused = False
        ref = stored_ref(intent.object_key, intent.object_version)
        key, version = ref.key, ref.version
    if version is None:
        raise Conflict("No content was uploaded for this intent.")
    try:
        data = store.get_verified(key, version, intent.expected_digest)
    except ObjectUnavailable as exc:
        # A store that could not answer is not a rejected archive. Closing the intent as rejected here would tell the
        # person their upload was refused when nothing was read at all, and the intent can never be reused after that.
        raise Unavailable("The object store could not be read. Try again.") from exc
    except ObjectDigestMismatch as exc:
        # The stored bytes are not the bytes the intent declared, which is the same condition as a substituted object:
        # the review must not read them, and the person is told the upload did not match (ERR-18).
        raise reject("digest_mismatch") from exc
    except ObjectStoreError as exc:
        raise reject("object_missing") from exc
    if len(data) != intent.expected_size:
        raise reject("digest_mismatch")
    try:
        validate_zip(data, limits)
    except ArchiveRejected as exc:
        raise reject(exc.code) from exc
    art = conn.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip',:l) RETURNING id"),
        {"p": intent.project_id, "a": intent.asset_id, "l": "upload"}).scalar_one()
    av = conn.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,"
             "provenance) VALUES (:p,:a,:k,:v,:d,:s,CAST(:prov AS jsonb)) RETURNING id"),
        {"p": intent.project_id, "a": art, "k": key, "v": version, "d": intent.expected_digest, "s": len(data),
         "prov": json.dumps({"upload_intent_id": str(intent.intent_id), "reused": reused})}).scalar_one()
    conn.execute(text("UPDATE upload_intents SET state='finalized', updated_at=:n WHERE id=:i"),
                 {"n": now, "i": intent.intent_id})
    return FinalizedArtifact(artifact_id=art, artifact_version_id=av, reused=reused)
