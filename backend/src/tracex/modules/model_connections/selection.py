"""Which model connection a scan runs with (D5).

Two questions, one module, so the answer cannot differ between the API that creates a scan and the worker that runs
it:

* **At creation** (``select_for_scan``) the account's connection that a new scan pins: verified ``ready``, not
  revoked, most recently verified first. A connection that is still ``pending_verification``, one the provider
  rejected, and one that is being verified right now are all passed over, because a scan that pinned one of those
  would start a run that cannot send a request. When the account has none, the answer is ``None`` and the scan is the
  deterministic-only scan it was before D5's wiring: the worker skips the specialist stage with
  ``model_not_configured`` instead of failing.
* **At run time** (``pinned_for_run``) the connection the run recorded, read as the gateway's own ``ModelConnection``.
  The status is read fresh, not remembered: a connection revoked between creation and the run answers
  ``connection_not_ready`` from the gateway, which is a definitive answer and never a provider outage.

Nothing here reads a secret. ``secret_ref`` travels as a reference the gateway resolves at dispatch, so a selection
can be logged, stored and asserted on without the key being anywhere near it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from tracex.intelligence.models.gateway import ModelConnection


@dataclass(frozen=True)
class SelectedConnection:
    """The connection a new scan pins: what the run row stores, and what status can show without a secret."""

    connection_id: UUID
    provider: str


def select_for_scan(conn: Connection, account_id: Any, *, provider: str | None = None) -> SelectedConnection | None:
    """The account's ready connection a new scan should pin, or None when it has none.

    ``provider`` narrows the choice to one provider; a caller with no preference passes nothing and the most recently
    verified ready connection wins, whichever provider it is. The order is total (verified_at, then created_at, then
    id), so two scans created from the same account in the same second pin the same connection.
    """
    row = conn.execute(
        text(
            "SELECT id, provider FROM model_connections "
            "WHERE account_id=:a AND status='ready' AND revoked_at IS NULL "
            "AND (CAST(:p AS text) IS NULL OR provider=:p) "
            "ORDER BY verified_at DESC NULLS LAST, created_at DESC, id LIMIT 1"
        ),
        {"a": account_id, "p": provider},
    ).first()
    return None if row is None else SelectedConnection(row.id, row.provider)


def pinned_for_run(engine: Engine, project_id: Any, run_id: Any) -> ModelConnection | None:
    """The connection this run recorded, in the shape the gateway takes, or None for a deterministic-only run.

    The status comes from the connection row as it is now. ``secret_ref`` is a reference; the gateway reads the value
    at dispatch and protects it while the request is in flight.
    """
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT c.id, c.account_id, c.provider, c.secret_ref, c.status FROM review_runs r "
                "JOIN model_connections c ON c.id=r.model_connection_id "
                "WHERE r.project_id=:p AND r.id=:r"
            ),
            {"p": project_id, "r": run_id},
        ).first()
    if row is None:
        return None
    return ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=row.account_id)
