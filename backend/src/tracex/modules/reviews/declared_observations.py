"""The declarations the run carries into dispatch: a policy version, and a link between two of them (P6.3).

The policy specialist is a reviewer of statements, and until this module there was nothing for it to be handed: a
declared policy reached the report at publish and never the dispatch, and a stored link reached coverage and nothing
else. Publication reads those rows again for its own purposes (``_declared_inputs``) and re-reads a policy's bytes to
check them against the recorded digest; that is a check on the bytes, at the end of the run. This is the input the run
is supposed to have from the start: one observation per declaration, built from the rows the review was created with,
before the Analysis Lead is asked to plan anything.

What this module is not: it does not read a policy's bytes, does not compare a digest, does not say what a declaration
means, and does not claim any specialist saw one. It carries what the stored rows say, so that the layer above it can
route a statement to the agent that assesses it and so that a report can point back at the row it came from.

The observation's shape is defined once, here (:class:`DeclaredObservation`), and the reference it carries is built from
durable ids - the artifact version, or the ordered pair a link names - so the same declaration carries the same
reference in every run of the project, and a reader of a report can get from the reference back to the row:

* ``declared-policy:<artifact version id>`` - the version the review was created with, which is the row the report's
  ``declared`` section already names by the same id;
* ``declared-link:<left artifact version id>:<right artifact version id>`` - the ordered pair, which is the pair the
  link's coverage row carries in its own ``artifact-link:`` check id (ADR-057).

Membership is the scope's, and the same read publication uses: a declaration is in this run when the scope recorded it,
so a policy uploaded after the review was created is in the next review and not in this one. Contracts are left out:
P6.3's specialist assesses a policy statement or a link, and a contract's bytes are not read by this phase at all.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

#: The ``kind`` a policy's observation carries. A declared observation is neither a rule match nor a model candidate, and
#: nothing may count it as a finding: it says what the owner declared, not what the code does.
DECLARED_POLICY = "declared_policy"

#: The ``kind`` a link's observation carries.
DECLARED_LINK = "declared_link"

#: The ``rule_id`` each kind carries. There is no rule behind either: the id names the producer, so a reader of an
#: observation can tell what wrote it without consulting a catalogue that has no entry for it.
RULE_POLICY = "declared.policy"
RULE_LINK = "declared.link"

#: The prefixes the two references carry, kept apart so a reference says which kind of declaration it names.
POLICY_REF_PREFIX = "declared-policy:"
LINK_REF_PREFIX = "declared-link:"


def policy_ref(artifact_version_id: Any) -> str:
    """The stable reference a policy observation carries: the artifact version the review was created with."""
    return f"{POLICY_REF_PREFIX}{artifact_version_id}"


def link_ref(left_artifact_version_id: Any, right_artifact_version_id: Any) -> str:
    """The stable reference a link observation carries: the ordered pair, left first, as the link table keys it."""
    return f"{LINK_REF_PREFIX}{left_artifact_version_id}:{right_artifact_version_id}"


@dataclass(frozen=True)
class DeclaredObservation:
    """One declaration, in the shape the dispatch reads observations in.

    ``payload`` is the statement itself: for a policy its version, its digest and the label it was stored under; for a
    link both endpoints with the digest declared for each, and the state the last check left the pair in. It also
    carries the stable reference, because that is how a declaration is named in the fact line a model is shown: the
    observation's own ``ref`` does not travel into an ``EvidenceItem`` (the agent side builds that from weakness, rule
    and locator, and a declaration has none of those), and a declaration must be nameable without a path.

    ``locator`` is empty on purpose - a declaration has no position in the snapshot, and inventing one would let a
    reader mistake a declaration for a finding about a line of code.
    """

    kind: str
    rule_id: str
    ref: str
    payload: Mapping[str, Any]

    def as_observation(self) -> dict[str, Any]:
        """The entry the dispatch is given: the fields every observation carries, with no capability and no tool.

        ``capability`` is null because no capability produced this and none reads it: the Analysis Lead routes a rule
        match by the tool that produced it, and a declaration has no tool. ``weakness_id`` is null for the same reason -
        a declaration is not a weakness, and giving it one would make it countable as a finding.
        """
        return {"kind": self.kind, "rule_id": self.rule_id, "ref": self.ref, "weakness_id": None, "capability": None,
                "tool_id": None, "tool_run": None, "observation_id": None, "locator": {}, "payload": dict(self.payload)}


def _policy_observation(row: Any) -> DeclaredObservation:
    """A policy version's observation: the version, the digest it was stored with, and the label a person reads."""
    ref = policy_ref(row.av_id)
    payload = {"ref": ref, "artifact_version_id": str(row.av_id), "artifact_id": str(row.artifact_id),
               "digest": str(row.digest), "label": str(row.label), "kind": str(row.kind),
               "size_bytes": row.size_bytes,
               "captured_at": row.created_at.isoformat() if row.created_at is not None else None}
    return DeclaredObservation(DECLARED_POLICY, RULE_POLICY, ref, payload)


def _link_observation(row: Any) -> DeclaredObservation:
    """A link's observation: both endpoints, the digest declared for each, and the verdict the last check left.

    The digests are the ones the link row holds - what the owner declared for each side - because that is the pair the
    link is a statement about. Whether those digests are the stored versions' own was settled when the link was verified
    (P6.2), and publication re-reads a policy's bytes for its own check; nothing here repeats either.
    """
    ref = link_ref(row.left_artifact_version_id, row.right_artifact_version_id)
    payload = {
        "ref": ref,
        "left": {"artifact_version_id": str(row.left_artifact_version_id), "digest": str(row.left_digest),
                 "label": str(row.left_label), "kind": str(row.left_kind)},
        "right": {"artifact_version_id": str(row.right_artifact_version_id), "digest": str(row.right_digest),
                  "label": str(row.right_label), "kind": str(row.right_kind)},
        "relation": str(row.relation), "state": str(row.state), "reason": row.reason,
    }
    return DeclaredObservation(DECLARED_LINK, RULE_LINK, ref, payload)


def declared_observations(conn: Connection, *, project_id: Any, scope_id: Any) -> list[DeclaredObservation]:
    """Every declaration this scope holds, as observations, in an order that does not depend on the rows' arrival.

    Two reads and no decision. The policies are the scope's ``policy`` artifacts, which is the membership publication
    uses, so the two stages cannot disagree about which declarations exist. The links are the ordered pairs whose two
    ends are both in this scope, whatever their state: a link that was verified is still a statement the owner made, and
    the state it carries is what the assessment is against. A link with a side the run did not analyse is not in this
    review at all (ADR-057).
    """
    policies = [
        _policy_observation(row) for row in conn.execute(text(
            "SELECT av.id AS av_id, av.artifact_id, av.digest, av.size_bytes, av.created_at, a.kind, "
            "coalesce(a.label, a.kind) AS label "
            "FROM scope_artifacts sa "
            "JOIN artifact_versions av ON av.id = sa.artifact_version_id "
            "JOIN artifacts a ON a.id = av.artifact_id "
            "WHERE sa.scope_id = :s AND sa.project_id = :p AND a.kind = 'policy'"), {"s": scope_id, "p": project_id})
    ]
    links = [
        _link_observation(row) for row in conn.execute(text(
            "SELECT al.left_artifact_version_id, al.left_digest, al.right_artifact_version_id, al.right_digest, "
            "al.relation, al.state, al.reason, "
            "coalesce(la.label, la.kind) AS left_label, la.kind AS left_kind, "
            "coalesce(ra.label, ra.kind) AS right_label, ra.kind AS right_kind "
            "FROM artifact_links al "
            "JOIN artifact_versions lv ON lv.id = al.left_artifact_version_id "
            "JOIN artifacts la ON la.id = lv.artifact_id "
            "JOIN artifact_versions rv ON rv.id = al.right_artifact_version_id "
            "JOIN artifacts ra ON ra.id = rv.artifact_id "
            "WHERE al.project_id = :p "
            "AND al.left_artifact_version_id IN (SELECT artifact_version_id FROM scope_artifacts WHERE scope_id = :s) "
            "AND al.right_artifact_version_id IN (SELECT artifact_version_id FROM scope_artifacts WHERE scope_id = :s) "
            "ORDER BY al.left_artifact_version_id, al.right_artifact_version_id"), {"p": project_id, "s": scope_id})
    ]
    return sorted(policies, key=lambda o: (o.ref,)) + sorted(links, key=lambda o: (o.ref,))


def dispatch_entries(conn: Connection, *, project_id: Any, scope_id: Any) -> list[dict[str, Any]]:
    """The entries the dispatch is given, in the shape :meth:`DeclaredObservation.as_observation` defines."""
    return [obs.as_observation() for obs in declared_observations(conn, project_id=project_id, scope_id=scope_id)]
