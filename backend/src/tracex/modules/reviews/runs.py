"""The run row's own lifecycle, and the scope a run pinned: the one module that writes ``review_runs``.

The engine drives a review but does not own the row that describes it. ``review_runs`` is read and written by the API
process too (creation, the status view, the owner's cancel), so the statements live here, with the feature, and the
engine calls them. The same goes for the rows a run pins its input to: ``run_scopes`` (which artifact version this run
reads), the declarations recorded on that scope, and the snapshot it published against.

Two rules this module keeps:

* **A run that has ended is never rewritten.** ``start`` only fills the columns of a run that has not ended, and the two
  endings are conditional on ``ended_at IS NULL``. A stop that lands twice, or a failure after a stop, writes nothing
  the second time.
* **The cancel check is one statement under ``FOR UPDATE``.** It is read inside the caller's transaction so the answer
  cannot go stale between the check and the writes that follow it: a stop that lands first is seen, and a stop that
  lands after the transaction commits is seen by the next fenced write.

It imports nothing from the engine or the agents, so the engine may call it and a feature module may import it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from tracex.infrastructure.database.schema import RUN_TERMINAL

#: The states a run never leaves, taken from the schema's own vocabulary rather than written out again: `RUN_TERMINAL`
#: is the tuple the `terminal_has_end` CHECK is built from, so a state added there is terminal here without a second
#: edit, and the two cannot drift. The engine's fallback stop watcher reads this.
TERMINAL = RUN_TERMINAL


class RunCancelled(Exception):
    """The run was cancelled. One class, defined here where the row is read and raised: the engine imports this one."""


def start(conn: Connection, run_id: Any, now: datetime) -> None:
    """Record that the run has started. ``started_at`` is set once, on the first attempt.

    ``ended_at IS NULL`` is the module's own first rule, and until now this was the one statement that did not carry it:
    the invariant held because every caller checks for a cancellation first and because the ``terminal_has_end`` CHECK
    aborts the transaction otherwise, which is the opposite of the no-op this promises (ERR-35).
    """
    conn.execute(
        text("UPDATE review_runs SET state='running', started_at=COALESCE(started_at,:n), updated_at=:n "
             "WHERE id=:r AND ended_at IS NULL"),
        {"n": now, "r": run_id},
    )


def finish(conn: Connection, run_id: Any, state: str, now: datetime) -> None:
    """Give the run its terminal state. A run that already ended keeps the ending it has."""
    conn.execute(
        text("UPDATE review_runs SET state=:s, ended_at=:n, updated_at=:n WHERE id=:r AND ended_at IS NULL"),
        {"s": state, "n": now, "r": run_id},
    )


def mark_cancelled(conn: Connection, run_id: Any, now: datetime) -> None:
    """Make the run terminal as cancelled. Written here because a run can end cancelled without the owner's stop."""
    conn.execute(
        text("UPDATE review_runs SET state='cancelled', ended_at=:n, updated_at=:n WHERE id=:r AND ended_at IS NULL"),
        {"n": now, "r": run_id},
    )


def cancel_all_for_project(conn: Connection, project_id: Any, now: datetime) -> int:
    """Cancel every run of a project that has not ended, for a project being deleted. Answers how many moved.

    The bulk form of :func:`mark_cancelled`, for the one caller that cancels a project's runs rather than a run: a
    project deletion names no run. It belongs here for the same reason the single one does, so a change to what
    ``cancelled`` means for a run reaches both.
    """
    return conn.execute(
        text("UPDATE review_runs SET state='cancelled', ended_at=COALESCE(ended_at,:n), updated_at=:n "
             "WHERE project_id=:p AND state NOT IN ('completed','partial','failed','cancelled')"),
        {"n": now, "p": project_id}).rowcount


def mark_failed(conn: Connection, run_id: Any, now: datetime) -> bool:
    """Make the run terminal as failed, and say whether this call is the one that did it."""
    return bool(conn.execute(
        text("UPDATE review_runs SET state='failed', ended_at=:n, updated_at=:n WHERE id=:r AND ended_at IS NULL"),
        {"n": now, "r": run_id},
    ).rowcount)


def state(conn: Connection, run_id: Any) -> str:
    """The run's own state, as the row says it."""
    return str(conn.execute(text("SELECT state FROM review_runs WHERE id=:r"), {"r": run_id}).scalar_one())


def is_cancelled(conn: Connection, run_id: Any) -> bool:
    """Whether the run's own row says cancelled. One statement, on a connection the caller already holds."""
    return state(conn, run_id) == "cancelled"


def require_not_cancelled(conn: Connection, run_id: Any) -> None:
    """Refuse to go on with a run its owner has stopped.

    Read under ``FOR UPDATE`` so the answer cannot go stale between the check and the writes that follow it in the same
    transaction: a stop that lands first is seen, and a stop that lands after this commits is seen by the next fenced
    write instead.
    """
    stopped = conn.execute(text("SELECT state FROM review_runs WHERE id=:r FOR UPDATE"), {"r": run_id}).scalar_one()
    if stopped == "cancelled":
        raise RunCancelled()


def manifest(conn: Connection, *, project_id: Any, run_id: Any) -> Any:
    """The manifest the scan recorded at creation, as a mapping, or None for a run that has none."""
    return conn.execute(
        text("SELECT id, schema_version, classifier_version, versions, budgets, config_digest "
             "FROM run_manifests WHERE project_id=:p AND run_id=:r"),
        {"p": project_id, "r": run_id}).mappings().first()


def scan_id(conn: Connection, run_id: Any) -> Any:
    """The scan's own public id, which the report carries so a reader can go back to the run."""
    return conn.execute(text("SELECT review_id FROM review_runs WHERE id=:r"), {"r": run_id}).scalar_one()


def started_at(conn: Connection, run_id: Any) -> datetime | None:
    """When the run first started. A resumed attempt inherits the time already spent: one review, one wall clock."""
    started: datetime | None = conn.execute(text("SELECT started_at FROM review_runs WHERE id=:r"),
                                            {"r": run_id}).scalar_one()
    return started


def scope_id(conn: Connection, project_id: Any, run_id: Any) -> Any:
    """The scope this run works in."""
    return conn.execute(text("SELECT id FROM run_scopes WHERE project_id=:p AND run_id=:r"),
                        {"p": project_id, "r": run_id}).scalar_one()


def pinned_scope(conn: Connection, run_id: Any) -> Any:
    """The run's pinned scope and the artifact version the review was created against.

    The pin is the scope's own row, not a lookup of the newest version: the version a review analyses has to be the one
    its request named, and a review whose pin is missing is a broken run rather than a reason to guess.
    """
    return conn.execute(
        text("SELECT s.id AS scope_id, s.asset_id, av.id AS av_id, av.object_key, av.object_version, av.digest "
             "FROM run_scopes s "
             "JOIN scope_artifacts sa ON sa.scope_id=s.id AND sa.project_id=s.project_id AND sa.run_id=s.run_id "
             "JOIN artifact_versions av ON av.id=sa.artifact_version_id AND av.project_id=s.project_id "
             "WHERE s.run_id=:r AND sa.role='source'"),
        {"r": run_id},
    ).one()


#: The role a declared input's row carries on the scope. ``source`` marks the version the review reads; every other
#: row on a scope is something the owner declared about it, and publication reads those by the artifact's kind, never by
#: this column, so the two roles cannot be confused for one another.
DECLARED = "declared"


def attach_declared(conn: Connection, *, project_id: Any, run_id: Any, scope_id: Any) -> None:
    """Record the owner's declarations on the scope, so the report can say what the code was judged against.

    A policy or a contract is not the thing a review reads, so its row is not the pin: ``pinned_scope`` filters on
    ``role='source'`` and stays one row. These rows are what ``_declared_inputs`` reads at publish, by the artifact's
    kind, and until this call nothing wrote one, so a stored policy could never reach a report (TRX-10).

    A declaration is recorded on every scope of the project, not only on the scope of the asset it hangs off: a policy
    is declared for the project and lives on its own asset, which no review ever scans, so a per-asset rule would leave
    it unreachable. The newest version of each artifact is recorded, once per scope, by the same rule the pin uses -
    ``created_at`` then ``seq``, because two versions written in one transaction share a timestamp - so a declaration
    uploaded after the request is not in this review, which is the same promise the pin makes.
    """
    conn.execute(
        text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
             "SELECT :p, :r, :s, newest.version_id, :role FROM ("
             "SELECT DISTINCT ON (a.id) av.id AS version_id FROM artifacts a "
             "JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
             "WHERE a.project_id=:p AND a.kind IN ('openapi', 'policy') "
             "ORDER BY a.id, av.created_at DESC, av.seq DESC) newest "
             "ON CONFLICT (scope_id, artifact_version_id) DO NOTHING"),
        {"p": project_id, "r": run_id, "s": scope_id, "role": DECLARED},
    )


def attach_snapshot(conn: Connection, project_id: Any, run_id: Any, scope_id: Any, snapshot_id: Any) -> None:
    """Pin the snapshot this run published against to the scope it worked in."""
    conn.execute(text("UPDATE run_scopes SET snapshot_id=:snapshot WHERE project_id=:p AND run_id=:r AND id=:s"),
                 {"snapshot": snapshot_id, "p": project_id, "r": run_id, "s": scope_id})
