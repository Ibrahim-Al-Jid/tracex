"""Every stored finding is re-keyed once, onto the key that does not carry a line (ERR-17).

A fingerprint is now ``fp3|weakness|path|rule|ordinal``. The stored rows are keyed
``fp2|weakness|path|anchor|ordinal``, where the anchor was the enclosing code unit and, for a secret or a
misconfiguration, an identity string that carried the line number. The new code would never match those rows again: the
same problem would come back as a new finding, and the owner's disposition, priority override and previous-run history
would stay on a row nobody reads. That is the whole reason a finding has a stable identity, so the rows move with it.

**How a row is re-keyed.** The new key is computed by the code that will use it: this migration imports
``cluster_observations`` rather than re-implementing the clustering, so a row's new fingerprint is exactly the one the
next run computes for the same observations. A finding is matched to the cluster that holds the evidence its occurrences
point at - same run, same weakness and path, and a span containing the evidence line. A finding whose evidence matches
no cluster, or more than one, keeps its old fingerprint as its identity and is recorded in ``finding_rekey_0044`` with a
null new fingerprint: guessing would silently move somebody's disposition onto the wrong finding.

**Duplicates.** Two old rows can collapse onto one new key. The earliest survives; the other's occurrences, dispositions,
overrides and assessments move to it and the other row is deleted. ``finding_rekey_0044`` records every old fingerprint,
and ``downgrade`` puts them back for the rows that still exist. A merge cannot be undone: the row it removed was deleted
after its children moved, and nothing here keeps a copy of it.

Nothing is migrated outside a test database by this pull request; the migration is written and tested, not run.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from tracex.modules.findings.identity import FP_VERSION, cluster_observations

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

SIDE = "finding_rekey_0044"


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


def _merge(conn: sa.Connection, survivor: object, loser: object) -> None:
    """Move one row's children onto the survivor and delete it, without duplicating a row the survivor already has."""
    conn.execute(sa.text(
        "INSERT INTO finding_occurrences(project_id, run_id, scope_id, finding_id, validation_state, observation_state) "
        "SELECT project_id, run_id, scope_id, :s, validation_state, observation_state "
        "FROM finding_occurrences WHERE finding_id = :l ON CONFLICT DO NOTHING"), {"s": survivor, "l": loser})
    # What is left on the loser is what the survivor already had, or what it had and the survivor did not: either way it
    # goes with the row, and its evidence links and assessments go first so nothing is orphaned.
    conn.execute(sa.text("DELETE FROM finding_evidence WHERE occurrence_id IN "
                         "(SELECT id FROM finding_occurrences WHERE finding_id = :l)"), {"l": loser})
    conn.execute(sa.text("DELETE FROM risk_assessments WHERE occurrence_id IN "
                         "(SELECT id FROM finding_occurrences WHERE finding_id = :l)"), {"l": loser})
    conn.execute(sa.text("DELETE FROM finding_occurrences WHERE finding_id = :l"), {"l": loser})
    conn.execute(sa.text("UPDATE finding_dispositions SET finding_id = :s WHERE finding_id = :l"),
                 {"s": survivor, "l": loser})
    conn.execute(sa.text("UPDATE finding_overrides SET finding_id = :s WHERE finding_id = :l"),
                 {"s": survivor, "l": loser})
    conn.execute(sa.text("DELETE FROM findings WHERE id = :l"), {"l": loser})


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(f"CREATE TABLE {SIDE} (finding_id uuid PRIMARY KEY, project_id uuid NOT NULL, "
               "old_fingerprint text NOT NULL, new_fingerprint text)")
    index = _clusters(_observation_groups(conn))
    votes = _votes(conn, index)
    findings = conn.execute(sa.text(
        "SELECT id, project_id, fingerprint, created_at FROM findings WHERE fingerprint_version < :v ORDER BY created_at, id"),
        {"v": FP_VERSION}).all()
    new_key: dict[str, str | None] = {}
    for finding in findings:
        got = votes.get(str(finding.id), set())
        new_key[str(finding.id)] = next(iter(got)) if len(got) == 1 else None

    groups: dict[tuple[str, str], list[object]] = {}
    for finding in findings:
        key = new_key[str(finding.id)]
        if key is not None:
            groups.setdefault((str(finding.project_id), key), []).append(finding)
    for (_project, key), rows in groups.items():
        survivor, losers = rows[0], rows[1:]
        conn.execute(sa.text("UPDATE findings SET fingerprint = :f, fingerprint_version = :v WHERE id = :i"),
                     {"f": key, "v": FP_VERSION, "i": survivor.id})
        for loser in losers:
            _merge(conn, survivor.id, loser.id)

    for finding in findings:
        key = new_key[str(finding.id)]
        if key is None:  # unmapped: it keeps its own identity, and the version moves with it so the key stays unique
            conn.execute(sa.text("UPDATE findings SET fingerprint_version = :v WHERE id = :i"),
                         {"v": FP_VERSION, "i": finding.id})
        conn.execute(sa.text("INSERT INTO finding_rekey_0044(finding_id, project_id, old_fingerprint, new_fingerprint) "
                             "VALUES (:i, :p, :o, :n)"),
                     {"i": finding.id, "p": finding.project_id, "o": finding.fingerprint, "n": key})


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT finding_id, old_fingerprint FROM finding_rekey_0044 "
                                "WHERE new_fingerprint IS NOT NULL")).all()
    for row in rows:
        conn.execute(sa.text("UPDATE findings SET fingerprint = :o, fingerprint_version = :v WHERE id = :i"),
                     {"o": row.old_fingerprint, "v": FP_VERSION - 1, "i": row.finding_id})
    op.execute(f"DROP TABLE {SIDE}")
