"""Cross-run comparison of findings (R1.2 C5, Blueprint 05).

A finding keeps one identity across runs (see identity.py). For one asset, this module compares the run being published with
what earlier finished runs recorded and gives every finding a state:

  new          never recorded for this asset before
  persisting   observed in the last run that recorded it, observed again now
  reopened     recorded as not observed by an earlier run, observed again now

and, for findings the earlier runs had observed that this run did not:

  not_observed    the run read the file and the check for that weakness executed, so the problem is gone from what was read
  not_comparable  the file was not read this run (moved, renamed, deleted, excluded) or no check for that weakness executed.
                  Nothing is recorded: absence of evidence is not evidence that the problem was fixed (ADR-024, Blueprint 05).

`not_observed` is not "fixed". It says the pinned checks no longer see the problem in this snapshot.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, bindparam, text

#: The terminal states whose findings are worth comparing with this run's: a run that completed, or finished partial,
#: has findings to read, and a failed or cancelled one does not. Two of the schema's four terminal states, so this is
#: its own decision rather than a copy of ``schema.RUN_TERMINAL``, and it has to stay inside that vocabulary: a state
#: the schema renames is a state this set no longer names, and the test beside it fails rather than the query going
#: quiet. Both queries below bind it, so the two states are written here once.
FINISHED = ("completed", "partial")


@dataclass(frozen=True)
class Last:
    finding_id: Any
    fingerprint: str
    weakness_id: str
    state: str  # observed | not_observed
    validation_state: str
    path: str | None


def load_history(conn: Connection, project_id: Any, asset_id: Any, run_id: Any) -> tuple[dict[str, Last], Any]:
    """Last recorded state per fingerprint over the asset's earlier finished runs, and the latest such run id."""
    rows = conn.execute(
        text("SELECT f.id AS finding_id, f.fingerprint, f.weakness_id, o.id AS occ, o.observation_state, o.validation_state, "
             "r.id AS run_id, r.ended_at FROM finding_occurrences o "
             "JOIN findings f ON f.project_id=o.project_id AND f.id=o.finding_id "
             "JOIN review_runs r ON r.project_id=o.project_id AND r.id=o.run_id "
             "JOIN run_scopes s ON s.project_id=o.project_id AND s.run_id=o.run_id AND s.id=o.scope_id "
             "WHERE o.project_id=:p AND s.asset_id=:a AND r.id<>:r AND r.state IN :finished "
             "ORDER BY r.ended_at, o.created_at, o.id")
        .bindparams(bindparam("finished", expanding=True)),
        {"p": project_id, "a": asset_id, "r": run_id, "finished": list(FINISHED)}).all()
    last_run = conn.execute(
        text("SELECT r.id FROM review_runs r JOIN run_scopes s ON s.project_id=r.project_id AND s.run_id=r.id "
             "WHERE r.project_id=:p AND s.asset_id=:a AND r.id<>:r AND r.state IN :finished "
             "ORDER BY r.ended_at DESC, r.id DESC LIMIT 1")
        .bindparams(bindparam("finished", expanding=True)),
        {"p": project_id, "a": asset_id, "r": run_id, "finished": list(FINISHED)}).scalar()
    latest: dict[str, Any] = {}
    for row in rows:
        latest[row.fingerprint] = row
    paths: dict[Any, str | None] = {}
    for fp, row in latest.items():
        if row.observation_state != "observed":
            continue
        paths[fp] = conn.execute(
            text("SELECT e.locator->>'path' FROM finding_evidence fe JOIN evidence e "
                 "ON e.project_id=fe.project_id AND e.run_id=fe.run_id AND e.id=fe.evidence_id "
                 "WHERE fe.project_id=:p AND fe.occurrence_id=:o ORDER BY e.id LIMIT 1"),
            {"p": project_id, "o": row.occ}).scalar()
    history = {fp: Last(row.finding_id, fp, row.weakness_id, row.observation_state, row.validation_state, paths.get(fp))
               for fp, row in latest.items()}
    return history, last_run


def state_of(history: dict[str, Last], fingerprint: str) -> str:
    last = history.get(fingerprint)
    if last is None:
        return "new"
    return "persisting" if last.state == "observed" else "reopened"


def decide_missing(last: Last, scanned: set[str], executed_weaknesses: set[str]) -> tuple[str, str | None]:
    """('not_observed', None) when the run could have seen the problem and did not, otherwise ('not_comparable', reason)."""
    if last.path is None or last.path not in scanned:
        return "not_comparable", "the file was not read in this run (moved, renamed, deleted or excluded); not guessed"
    if last.weakness_id not in executed_weaknesses:
        return "not_comparable", f"no check for {last.weakness_id} executed in this run"
    return "not_observed", None


def record_missing(conn: Connection, project_id: Any, run_id: Any, scope_id: Any, history: dict[str, Last],
                   current: set[str], scanned: set[str], executed_weaknesses: set[str]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {"not_observed": [], "not_comparable": []}
    for fp in sorted(history):
        last = history[fp]
        if fp in current or last.state != "observed":
            continue
        verdict, reason = decide_missing(last, scanned, executed_weaknesses)
        entry: dict[str, Any] = {"finding_id": str(last.finding_id), "fingerprint": fp, "weakness_id": last.weakness_id,
                                 "path": last.path}
        if verdict == "not_observed":
            conn.execute(
                text("INSERT INTO finding_occurrences(project_id,finding_id,run_id,scope_id,validation_state,observation_state) "
                     "VALUES (:p,:f,:r,:s,:v,'not_observed')"),
                {"p": project_id, "f": last.finding_id, "r": run_id, "s": scope_id, "v": last.validation_state})
        else:
            entry["reason"] = reason
        out[verdict].append(entry)
    return out
