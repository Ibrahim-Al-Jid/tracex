"""Verified links between two artifact versions (P6.2, ADR-057).

A link is the owner's statement that one artifact version refers to another - a contract that describes the API a policy
governs, a policy that names the contract it applies to. What this module does is decide whether the statement holds and
write the verdict:

* both sides are resolved in the project. A side that is not there, or a version a newer version of the same artifact has
  superseded, is a mistake in the request: ``422`` with the reason, and no row written. The refusal is the record, not a
  coverage row (ADR-057);
* the digest declared for each side is compared with the digest the stored version actually carries. Both matching is
  ``verified``, and the row carries no reason; anything else is ``mismatch``, and the row names the side that disagreed;
* there is no "store without checking" path. A link nobody verified is a claim the product cannot stand behind, so this
  module has no way to write one.

Re-verification replaces the row's verdict rather than appending a second one: one ordered pair is one statement whose
answer is the last check taken, and the history of who checked what is in ``audit_events``. The pair is ordered because a
link says "this one refers to that one"; A to B is not B to A, and both directions are two statements that may both exist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.errors import Unprocessable
from tracex.core.ids import parse_id
from tracex.core.pagination import decode_cursor, paginate, ts_key
from tracex.infrastructure.database.schema import LINK_RELATIONS
from tracex.security import audit

#: A digest as the table stores it. Checked here as well so a caller gets a sentence rather than a constraint violation.
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: The one relation a link may declare today. The schema allows no other, so a value outside it is a caller mistake.
RELATION = "references"


@dataclass(frozen=True)
class Link:
    """One link as the domain sees it: the ordered pair, what was declared for each side, and the verdict."""

    link_id: Any
    left_artifact_version_id: Any
    right_artifact_version_id: Any
    left_digest: str
    right_digest: str
    state: str
    relation: str
    reason: str | None
    created_at: datetime | None = None


def _stored_digest(conn: Connection, *, project_id: Any, artifact_version_id: Any, side: str) -> str:
    """The digest the stored version holds, or a refusal naming what is wrong with that side.

    Two refusals, one query: the version is not in the project (the same answer for a version in another project, so
    nothing enumerates), or a newer version of the same artifact has superseded it - a link to bytes the project has
    moved past is a mistake in the request, not a fact to store. ``seq`` is what "the newest version" means in this
    schema, which is why the comparison is against it and not against a timestamp.
    """
    row = conn.execute(
        text("SELECT v.digest, v.seq, (SELECT max(n.seq) FROM artifact_versions n "
             "WHERE n.project_id=v.project_id AND n.artifact_id=v.artifact_id) AS newest "
             "FROM artifact_versions v WHERE v.id=:v AND v.project_id=:p"),
        {"v": artifact_version_id, "p": project_id}).first()
    if row is None:
        raise Unprocessable(f"The {side} artifact version does not exist in this project.")
    if row.seq < row.newest:
        raise Unprocessable(f"The {side} artifact version has been superseded by a newer version of the same artifact.")
    return str(row.digest)


def verify(conn: Connection, *, project_id: Any, left_artifact_version_id: str, right_artifact_version_id: str,
           left_digest: str, right_digest: str, actor_id: Any, relation: str = RELATION) -> tuple[Link, bool]:
    """Verify one ordered pair and write the verdict, returning the row and whether it was created.

    ``True`` means the pair is new and the caller should answer 201; ``False`` means an existing row's verdict was
    replaced and the caller should answer 200. Nothing is written until every refusal has been passed.

    Every accepted call re-reads both stored digests, so a repeat is a revalidation of the bytes as they are now and
    not a replay of the earlier answer, and every accepted call records its own audit event.
    """
    if relation not in LINK_RELATIONS:
        raise Unprocessable(f"relation must be one of {', '.join(LINK_RELATIONS)}")
    for name, digest in (("left_digest", left_digest), ("right_digest", right_digest)):
        if not _SHA256.match(digest):
            raise Unprocessable(f"{name} must be a lowercase SHA-256 digest.")

    left = parse_id(left_artifact_version_id)
    right = parse_id(right_artifact_version_id)
    if left is None or right is None:
        raise Unprocessable("A link names two artifact versions by id.")
    if left == right:
        raise Unprocessable("A link needs two different artifact versions.")

    stored_left = _stored_digest(conn, project_id=project_id, artifact_version_id=left, side="left")
    stored_right = _stored_digest(conn, project_id=project_id, artifact_version_id=right, side="right")
    wrong = [side for side, declared, stored in (("left", left_digest, stored_left),
                                                 ("right", right_digest, stored_right)) if declared != stored]
    state = "mismatch" if wrong else "verified"
    reason = None if not wrong else f"{' and '.join(wrong)} digest does not match the stored version"

    row = conn.execute(
        text("INSERT INTO artifact_links(project_id,left_artifact_version_id,right_artifact_version_id,left_digest,"
             "right_digest,state,relation,reason) VALUES (:p,:l,:r,:ld,:rd,:s,:rel,:why) "
             "ON CONFLICT ON CONSTRAINT uq_artifact_links_project_left_right DO UPDATE SET "
             "left_digest=EXCLUDED.left_digest, right_digest=EXCLUDED.right_digest, state=EXCLUDED.state, "
             "relation=EXCLUDED.relation, reason=EXCLUDED.reason, updated_at=now() "
             "RETURNING id, created_at, (xmax = 0) AS created"),
        {"p": project_id, "l": left, "r": right, "ld": left_digest, "rd": right_digest, "s": state,
         "rel": relation, "why": reason}).first()
    if row is None:  # pragma: no cover - the statement either returns the row or raises
        raise Unprocessable("The link could not be written.")

    audit.record(conn, event_type="artifact.link", outcome="allowed", actor_id=actor_id, project_id=project_id,
                 target_id=str(row.id), policy_version="p6.2")
    return Link(link_id=row.id, left_artifact_version_id=left, right_artifact_version_id=right,
                left_digest=left_digest, right_digest=right_digest, state=state, relation=relation, reason=reason,
                created_at=row.created_at), bool(row.created)


def page(conn: Connection, *, project_id: Any, size: int, cursor: str | None, secret: bytes
         ) -> tuple[list[Link], str | None]:
    """One page of a project's links, oldest first, with the cursor that continues it.

    The same keyset the other list routes use: one row per ordered pair, ordered by ``(created_at, id)``, so a row added
    between two requests cannot shift the page and the cost does not grow with the page number. The cursor is bound to
    this list and this project, so a cursor from another list, another project or another account is refused as
    malformed rather than answered with rows the caller did not ask for.
    """
    scope = f"artifact-links:{project_id}"
    after = decode_cursor(secret, scope, cursor, 2) if cursor else None
    rows = conn.execute(
        text("SELECT id,left_artifact_version_id,right_artifact_version_id,left_digest,right_digest,state,relation,"
             "reason,created_at FROM artifact_links WHERE project_id=:p "
             "AND (CAST(:ts AS timestamptz) IS NULL OR (created_at, id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid))) "
             "ORDER BY created_at,id LIMIT :l"),
        {"p": project_id, "l": size + 1, "ts": after[0] if after else None,
         "id": after[1] if after else None}).all()
    found = paginate(rows, size, secret, scope, lambda r: [ts_key(r.created_at), str(r.id)])
    return [Link(link_id=r.id, left_artifact_version_id=r.left_artifact_version_id,
                 right_artifact_version_id=r.right_artifact_version_id, left_digest=r.left_digest,
                 right_digest=r.right_digest, state=r.state, relation=r.relation, reason=r.reason,
                 created_at=r.created_at) for r in found.rows], found.next_cursor
