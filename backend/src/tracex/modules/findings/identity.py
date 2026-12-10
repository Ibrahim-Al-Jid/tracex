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

from dataclasses import dataclass, field
from typing import Any

from tracex.core.findings import finding_id_for
from tracex.modules.code_intelligence.model import CodeIndex, IndexedSymbol

FP_VERSION = 2
ANCHOR_KINDS = {"function", "method", "route", "middleware", "class", "router"}


@dataclass
class Cluster:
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
    """The finding's stable id, computed by the seam so one rule serves the schema and the database.

    ``FP_VERSION`` stays here because the database reads it, and :func:`tracex.core.findings.finding_id_for` produces
    exactly ``fp{FP_VERSION}|...`` hashed: the two cannot drift apart without the parity test failing.
    """
    return finding_id_for(weakness_id, path, anchor, ordinal)


def rekey_finding(finding: Any, index: CodeIndex | None) -> Any:
    """The adapter's finding with its id re-keyed to the enclosing named code unit.

    An adapter holds no code index, so it computes the id over the whole module. This is the stage that has the index:
    it recomputes the same fingerprint from the weakness, the path and the unit that contains the reported line, which
    is the anchor ``_anchor`` returns for an observation. Two tools reporting one weakness in one unit land on the same
    id here even when they reported different lines, and ``merge_reports`` can then put both reporters on one finding.
    A finding with no mapped weakness keeps its id: an unmapped rule has no row to merge under.
    """
    weakness_id = getattr(getattr(finding, "weakness", None), "weakness_id", None)
    if not weakness_id:
        return finding
    line = finding.location.start_line or 1
    return finding.model_copy(update={
        "finding_id": fingerprint(weakness_id, finding.location.path, _anchor(index, finding.location.path, line), 0)})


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
    ordered = sorted(observations, key=lambda o: (o["weakness_id"], o["locator"]["path"], o["locator"]["start_line"],
                                                  o["locator"]["end_line"], o.get("rule_id", "")))
    clusters: list[Cluster] = []
    for o in ordered:
        loc = o["locator"]
        last = clusters[-1] if clusters else None
        if last and last.weakness_id == o["weakness_id"] and last.path == loc["path"] and loc["start_line"] <= last.end_line:
            last.observations.append(o)
            last.end_line = max(last.end_line, loc["end_line"])
            continue
        clusters.append(Cluster(o["weakness_id"], loc["path"], loc["start_line"], loc["end_line"], [o]))
    seen: dict[tuple[str, str, str], int] = {}
    for o in sorted(keyed, key=lambda o: (o["weakness_id"], o["locator"]["path"], o["identity"])):
        loc = o["locator"]
        clusters.append(Cluster(o["weakness_id"], loc["path"], loc.get("start_line") or 0, loc.get("end_line") or 0,
                                [o], anchor=f"dep:{o['identity']}"))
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
