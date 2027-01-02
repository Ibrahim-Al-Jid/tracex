"""Every stored finding is re-keyed once, onto the key that does not carry a line (ERR-17).

A fingerprint is now ``fp3|weakness|path|rule|ordinal``. The stored rows are keyed
``fp2|weakness|path|anchor|ordinal``, where the anchor was the enclosing code unit and, for a secret or a
misconfiguration, an identity string that carried the line number. The new code would never match those rows again: the
same problem would come back as a new finding, and the owner's disposition, priority override and previous-run history
would stay on a row nobody reads. That is the whole reason a finding has a stable identity, so the rows move with it.

**How a row is re-keyed.** This revision freezes fingerprint generation 3. A finding is matched to the cluster that holds the evidence its occurrences
point at - same run, same weakness and path, and a span containing the evidence line. A finding whose evidence matches
no cluster, or more than one, keeps its old fingerprint as its identity and is recorded in ``finding_rekey_0044`` with a
null new fingerprint: guessing would silently move somebody's disposition onto the wrong finding.

**Collisions stop the migration.** Two old rows can propose the same new key. Nothing is merged, deleted or moved
between findings: the migration preflights every proposed key, and if two rows would share one it aborts before writing
anything, naming the project, the key and the row ids and nothing else - no paths, no evidence, no content, because the
message goes to a deployment log. A person decides what to do with the pair. That is the same stance the unmatched rows
take, and it is why this migration has no downgrade gap: there is no merge, so no row is ever deleted and every old
fingerprint is still there to restore.

Nothing is migrated outside a test database by this pull request; the migration is written and tested, not run.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from alembic import op

FP_VERSION = 3

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

SIDE = "finding_rekey_0044"


# Frozen fp3 semantics. A later detector upgrade cannot change the replay of this revision.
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
    #: The analyzer's own id for what it reported, taken from the observation's ``rule_id``. It replaces the code-unit
    #: anchor in the fingerprint: the anchor was built from an identity string that carried the line number for secrets
    #: and misconfigurations, so the same problem became a new finding when a line above it moved (ERR-17).
    rule: str = ""
    #: The finding's rank among the findings with the same weakness, path and rule, ordered by line. A line that shifts
    #: does not change it, and two findings only swap when they cross.
    ordinal: int = 0

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.weakness_id, self.path, self.rule, self.ordinal)


def fingerprint(weakness_id: str, path: str, rule: str, ordinal: int) -> str:
    return hashlib.sha256(f"fp{FP_VERSION}|{weakness_id}|{path}|{rule}|{ordinal}".encode()).hexdigest()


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


def cluster_observations(observations: list[dict[str, Any]], index: None) -> list[Cluster]:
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
        clusters.append(Cluster(o["weakness_id"], loc["path"], start, end, [o], rule=str(o.get("rule_id") or "")))
    # The four rules of the merge, in the order they apply (detection catalogue, step 0.4): an alias collapses into the one name
    # the group shares, an exact tuple is one observation reported twice, two engines on the same weakness and code
    # unit are one finding holding both, and two weaknesses never merge however close their lines are - the clusters
    # above are keyed on the weakness first, so a second concept on the same line opens a second cluster.
    #
    # One cluster per canonical identity, which is what keeps two advisories on one package apart, and never keyed on
    # the identity string itself: that string carried the line for a secret and for a misconfiguration, so the same
    # problem became a new finding when a line above it moved (ERR-17). The rule and the ordinal separate them now.
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for o in sorted(keyed, key=lambda o: (o["weakness_id"], o["locator"]["path"], canonical_identity(o))):
        grouped.setdefault((o["weakness_id"], o["locator"]["path"], canonical_identity(o)), []).append(o)
    for (_weakness, _path, _ident), identity_group in grouped.items():
        first = identity_group[0]
        loc = first["locator"]
        clusters.append(Cluster(first["weakness_id"], loc["path"], loc.get("start_line") or 0,
                                max(o["locator"].get("end_line") or 0 for o in identity_group), identity_group,
                                rule=str(first.get("rule_id") or "")))
    # The ordinal is the finding's rank among the findings of its rule in its file, ordered by line: a line that shifts
    # does not change it, and two findings only swap when they cross (ERR-17). Ties on a line are broken by the
    # canonical identity, so the rank never depends on the order the observations arrived in.
    by_key: dict[tuple[str, str, str], list[Cluster]] = {}
    for c in clusters:
        by_key.setdefault((c.weakness_id, c.path, c.rule), []).append(c)
    for same_key in by_key.values():
        same_key.sort(key=lambda cluster: (cluster.start_line, cluster.end_line,
                                           canonical_identity(cluster.observations[0])
                                           if cluster.observations[0].get("identity") else ""))
        for rank, cluster in enumerate(same_key):
            cluster.ordinal = rank
    return clusters


def _observation_groups(conn: sa.Connection) -> dict[tuple[str, str], list[dict[str, object]]]:
    """The stored observations, grouped by the run that made them, shaped the way the clustering reads them."""
    rows = conn.execute(sa.text("SELECT project_id, run_id, rule_id, locator, normalized_payload FROM observations")).all()
    grouped: dict[tuple[str, str], list[dict[str, object]]] = {}
    for row in rows:
        payload = row.normalized_payload or {}
        locator = row.locator or {}
        if not payload.get("weakness_id") or not locator.get("path"):
            continue
        observation: dict[str, object] = {"weakness_id": payload["weakness_id"], "rule_id": row.rule_id,
                                          "locator": locator, "payload": payload}
        if payload.get("identity"):
            observation["identity"] = payload["identity"]
        grouped.setdefault((str(row.project_id), str(row.run_id)), []).append(observation)
    return grouped


def _clusters(grouped: dict[tuple[str, str], list[dict[str, object]]]) -> dict[tuple[str, str, str, str], list[tuple[int, int, str]]]:
    """(project, run, weakness, path) -> the spans and fingerprints the new code computes for that run."""
    index: dict[tuple[str, str, str, str], list[tuple[int, int, str]]] = {}
    for (project, run), observations in grouped.items():
        for cluster in cluster_observations(list(observations), None):  # type: ignore[arg-type]
            index.setdefault((project, run, cluster.weakness_id, cluster.path), []).append(
                (cluster.start_line, cluster.end_line, cluster.fingerprint))
    return index


def _votes(conn: sa.Connection, index: dict[tuple[str, str, str, str], list[tuple[int, int, str]]]) -> dict[str, set[str]]:
    """finding id -> the fingerprints its own evidence points at, one vote per evidence row."""
    rows = conn.execute(sa.text(
        "SELECT f.id AS finding_id, f.project_id, f.weakness_id, o.run_id, e.locator AS locator "
        "FROM findings f "
        "JOIN finding_occurrences o ON o.finding_id = f.id AND o.project_id = f.project_id "
        "JOIN finding_evidence fe ON fe.occurrence_id = o.id AND fe.run_id = o.run_id "
        "JOIN evidence e ON e.id = fe.evidence_id AND e.run_id = o.run_id "
        "WHERE f.fingerprint_version < :v"), {"v": FP_VERSION}).all()
    votes: dict[str, set[str]] = {}
    for row in rows:
        locator = row.locator or {}
        line = locator.get("start_line")
        spans = index.get((str(row.project_id), str(row.run_id), row.weakness_id, locator.get("path")), [])
        for start, end, fingerprint in spans:
            if (start == 0 and end == 0 and not line) or (line and start <= line <= end):
                votes.setdefault(str(row.finding_id), set()).add(fingerprint)
    return votes


class FindingCollision(RuntimeError):
    """Two stored findings would take the same key, so the migration stops and a person looks at the pair.

    The message names the project, the key and the row ids. Nothing else: no path, no evidence, no payload. It is read in
    a deployment log by whoever is on call, and a migration is not a place to copy a customer's code into.
    """


def _collisions(new_key: dict[str, str | None], findings: list[object]) -> list[str]:
    """Every proposed key that more than one row would take, as ``project key row,row``, sorted and deduplicated."""
    seen: dict[tuple[str, str], list[str]] = {}
    for finding in findings:
        key = new_key[str(finding.id)]
        if key is not None:
            seen.setdefault((str(finding.project_id), key), []).append(str(finding.id))
    return [f"project {project} key {key} rows {', '.join(sorted(rows))}"
            for (project, key), rows in sorted(seen.items()) if len(rows) > 1]


def upgrade() -> None:
    conn = op.get_bind()
    index = _clusters(_observation_groups(conn))
    votes = _votes(conn, index)
    findings = conn.execute(sa.text(
        "SELECT id, project_id, fingerprint, created_at FROM findings WHERE fingerprint_version < :v ORDER BY created_at, id"),
        {"v": FP_VERSION}).all()
    new_key: dict[str, str | None] = {}
    for finding in findings:
        got = votes.get(str(finding.id), set())
        new_key[str(finding.id)] = next(iter(got)) if len(got) == 1 else None

    # Nothing is written before this check: a collision stops the migration with the rows untouched, so a person can look
    # at the pair and decide, and no finding's state is ever transferred to another finding.
    collisions = _collisions(new_key, findings)
    if collisions:
        raise FindingCollision("finding re-key collision; nothing was changed: " + "; ".join(collisions))

    op.execute(f"CREATE TABLE {SIDE} (finding_id uuid PRIMARY KEY, project_id uuid NOT NULL, "
               "old_fingerprint text NOT NULL, new_fingerprint text)")
    for finding in findings:
        key = new_key[str(finding.id)]
        if key is None:  # unmapped: it keeps its own identity, and the version moves with it so the key stays unique
            conn.execute(sa.text("UPDATE findings SET fingerprint_version = :v WHERE id = :i"),
                         {"v": FP_VERSION, "i": finding.id})
        else:
            conn.execute(sa.text("UPDATE findings SET fingerprint = :f, fingerprint_version = :v WHERE id = :i"),
                         {"f": key, "v": FP_VERSION, "i": finding.id})
        conn.execute(sa.text("INSERT INTO finding_rekey_0044(finding_id, project_id, old_fingerprint, new_fingerprint) "
                             "VALUES (:i, :p, :o, :n)"),
                     {"i": finding.id, "p": finding.project_id, "o": finding.fingerprint, "n": key})


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT finding_id, old_fingerprint FROM finding_rekey_0044")).all()
    for row in rows:
        conn.execute(sa.text("UPDATE findings SET fingerprint = :o, fingerprint_version = :v WHERE id = :i"),
                     {"o": row.old_fingerprint, "v": FP_VERSION - 1, "i": row.finding_id})
    op.execute(f"DROP TABLE {SIDE}")
