"""Stable finding identity and candidate merging (TRX-18, TEST-006, Blueprint 05).

A fingerprint answers "is this the same logical problem as in an earlier run?". It is built from the weakness,
the file and the enclosing code unit, plus an ordinal when one unit holds several distinct problems. It does
not contain the run id, the snapshot digest, a line number or a tool rule id, so:
  * the same problem keeps its identity when lines shift or another tool also reports it,
  * two different problems in one file stay separate findings (never merged on weakness or file alone),
  * observations that overlap on the same weakness and file are merged into one candidate with all their evidence.
A moved or renamed file gets a new fingerprint. Blueprint 05 says uncertain cross-revision matches need review,
so that case is not guessed here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from tracex.modules.code_intelligence.model import CodeIndex, IndexedSymbol

FP_VERSION = 2
ANCHOR_KINDS = {"function", "method", "route", "middleware", "class", "router"}


@dataclass
class Cluster:
    """One finding's observations. ``start_line`` and ``end_line`` are zero when the tool reported no span at all.

    A check that is not about one line - a Dockerfile's image user, a Pod's missing security context - reports the file
    and nothing else, and its locator carries no line keys. Zero is the span for that finding, as it already is for a
    dependency advisory: the report names the file and no line, and no reader has to invent a place the tool never
    pointed at.
    """

    weakness_id: str
    path: str
    start_line: int
    end_line: int
    observations: list[dict[str, Any]] = field(default_factory=list)
    anchor: str = "module"
    ordinal: int = 0

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.weakness_id, self.path, self.anchor, self.ordinal)


def fingerprint(weakness_id: str, path: str, anchor: str, ordinal: int) -> str:
    return hashlib.sha256(f"fp{FP_VERSION}|{weakness_id}|{path}|{anchor}|{ordinal}".encode()).hexdigest()


def _anchor(index: CodeIndex | None, path: str, line: int) -> str:
    """The smallest named code unit that contains the line; line-dependent names are not used."""
    if index is None:
        return "module"
    best: IndexedSymbol | None = None
    for s in index.symbols:
        if s.path != path or s.kind not in ANCHOR_KINDS or s.name.startswith("<handler@"):
            continue
        if not (s.start_line <= line <= s.end_line):
            continue
        if best is None or (s.end_line - s.start_line, s.key) < (best.end_line - best.start_line, best.key):
            best = s
    return f"{best.kind}:{best.name}" if best else "module"


def canonical_identity(observation: dict[str, Any]) -> str:
    """The identity an observation is grouped by, with the advisory's other names folded in (detection catalogue, step 0.4).

    A dependency advisory arrives with one id as its identity and the rest of its names in ``payload.aliases``: the
    same advisory is GHSA-xxxx to one engine and CVE-yyyy to another, and a second scan can name it the other way
    round. Grouping on the id alone would make those two findings for one problem, so the group is the smallest name
    the observation carries, which is stable whichever engine reported it first. The package part of the identity is
    kept: two advisories on two packages are two problems even when they share a CVE.
    """
    identity = str(observation["identity"])
    recorded = (observation.get("payload") or {}).get("aliases") or []
    aliases: list[str] = [alias for alias in recorded if isinstance(alias, str) and alias]
    if not aliases:
        return identity
    package, separator, advisory = identity.rpartition("|")
    if not separator:
        return min([identity, *aliases])
    return f"{package}|{min([advisory, *aliases])}"


def cluster_observations(observations: list[dict[str, Any]], index: CodeIndex | None) -> list[Cluster]:
    """Merge observations that overlap on the same weakness and file; keep other root causes separate.

    Each observation needs ``weakness_id`` and ``locator`` (path, start_line, end_line). Output order is deterministic.
    """
    # An observation with an ``identity`` (a dependency advisory on a package version, a secret, a failing
    # misconfiguration) is its own finding: its anchor is the identity, so it is stable when the lockfile is reordered
    # or the same secret appears again. It keeps the line the tool pointed at: a dependency advisory has none and stays
    # at zero, while a secret or a misconfiguration carries the range a reader needs to open the file.
    keyed = [o for o in observations if o.get("identity")]
    observations = [o for o in observations if not o.get("identity")]
    ordered = sorted(observations, key=lambda o: (o["weakness_id"], o["locator"]["path"],
                                                  o["locator"].get("start_line") or 0,
                                                  o["locator"].get("end_line") or 0, o.get("rule_id", "")))
    clusters: list[Cluster] = []
    for o in ordered:
        loc = o["locator"]
        start, end = loc.get("start_line") or 0, loc.get("end_line") or 0
        last = clusters[-1] if clusters else None
        if last and last.weakness_id == o["weakness_id"] and last.path == loc["path"] and start <= last.end_line:
            last.observations.append(o)
            last.end_line = max(last.end_line, end)
            continue
        clusters.append(Cluster(o["weakness_id"], loc["path"], start, end, [o]))
    seen: dict[tuple[str, str, str], int] = {}
    # The four rules of the merge, in the order they apply (detection catalogue, step 0.4): an alias collapses into the one name
    # the group shares, an exact tuple is one observation reported twice, two engines on the same weakness and code
    # unit are one finding holding both, and two weaknesses never merge however close their lines are - the clusters
    # above are keyed on the weakness first, so a second concept on the same line opens a second cluster.
    for o in sorted(keyed, key=lambda o: (o["weakness_id"], o["locator"]["path"], canonical_identity(o))):
        loc = o["locator"]
        ident = canonical_identity(o)
        anchor = f"dep:{ident}"
        if clusters and clusters[-1].anchor == anchor and clusters[-1].path == loc["path"] \
                and clusters[-1].weakness_id == o["weakness_id"]:
            clusters[-1].observations.append(o)
            continue
        clusters.append(Cluster(o["weakness_id"], loc["path"], loc.get("start_line") or 0, loc.get("end_line") or 0,
                                [o], anchor=anchor))
    for c in clusters:
        if c.anchor != "module":
            continue
        c.anchor = _anchor(index, c.path, c.start_line)
        key = (c.weakness_id, c.path, c.anchor)
        c.ordinal = seen.get(key, 0)
        seen[key] = c.ordinal + 1
    return clusters


def cluster_candidates_apart(tool_observations: list[dict[str, Any]], candidates: list[dict[str, Any]],
                             index: CodeIndex | None) -> list[Cluster]:
    """Cluster deterministic observations first, then model candidates apart from them (H4).

    A model candidate never touches a deterministic cluster: it cannot move its start line, join two clusters or
    change which observation anchors the fingerprint, because the tool clusters are finished before any candidate is
    looked at. Candidates cluster among themselves, and when a candidate cluster would take the identity of a rule
    cluster (same weakness, file and enclosing unit) its ordinal moves past the taken ones, so it stays a separate finding.
    """
    clusters = cluster_observations(tool_observations, index)
    taken = {c.fingerprint for c in clusters}
    for cand in cluster_observations(candidates, index):
        while cand.fingerprint in taken:
            cand.ordinal += 1
        taken.add(cand.fingerprint)
        clusters.append(cand)
    return clusters
