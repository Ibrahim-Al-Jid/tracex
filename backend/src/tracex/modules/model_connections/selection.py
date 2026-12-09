"""Which model connection a scan runs with (D5).

Two questions, one module, so the answer cannot differ between the API that creates a scan and the worker that runs
it:

* **At creation** (``pin_for_scan``) the connection the caller named, if any: the account's own, not revoked and
  ``ready``. Model use is opt-in per scan, so a scan that names none is the deterministic-only scan it was before
  D5's wiring (the worker skips the specialist stage with ``model_not_configured``) whatever the account holds.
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

from tracex.agents.models.gateway import ModelConnection
from tracex.agents.models.selector import ModelProfile
from tracex.core.errors import Unprocessable
from tracex.modules.model_connections.verification import owned_connection


@dataclass(frozen=True)
class SelectedConnection:
    """The connection a new scan pins: what the run row stores, and what status can show without a secret."""

    connection_id: UUID
    provider: str


def pin_for_scan(conn: Connection, account_id: Any, connection_id: str | None) -> SelectedConnection | None:
    """The connection a new scan pins, from the one id the caller named, or None when it named none.

    Model use is opt-in per scan: a caller that passes no ``model_connection_id`` gets the deterministic-only scan, even
    when the account has a ready connection. A named connection must be the account's own and not revoked (another
    account's, a revoked one and a malformed id all answer not found, so the answer never confirms that an id exists),
    and it must be ``ready`` (anything else is the caller's to fix and answers unprocessable, before anything is stored).
    """
    if connection_id is None:
        return None
    row = owned_connection(conn, account_id, connection_id)
    if row.status != "ready":
        raise Unprocessable("The model connection is not ready. Verify it first.")
    return SelectedConnection(row.id, row.provider)


def run_summary(conn: Connection, *, project_id: Any, run_id: Any) -> Any:
    """The connection a run pinned and what the review's budget row says it spent.

    One statement joining the connection the run named with the run's own budget row, so the report's model block is
    read from the two owners rather than from the engine's SQL.
    """
    return conn.execute(
        text("SELECT mc.id AS connection_id, mc.provider, rb.calls, rb.charged_tokens, rb.stopped "
             "FROM review_runs r LEFT JOIN model_connections mc ON mc.id=r.model_connection_id "
             "LEFT JOIN review_budgets rb ON rb.project_id=r.project_id AND rb.run_id=r.id "
             "WHERE r.project_id=:p AND r.id=:r"), {"p": project_id, "r": run_id}).one()


def pinned_for_run(engine: Engine, project_id: Any, run_id: Any) -> ModelConnection | None:
    """The connection this run recorded, in the shape the gateway takes, or None for a deterministic-only run.

    The status comes from the connection row as it is now. ``secret_ref`` is a reference; the gateway reads the value
    at dispatch and protects it while the request is in flight.
    """
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT c.id, c.account_id, c.provider, c.secret_ref, c.status, r.selected_model FROM review_runs r "
                "JOIN model_connections c ON c.id=r.model_connection_id "
                "WHERE r.project_id=:p AND r.id=:r"
            ),
            {"p": project_id, "r": run_id},
        ).first()
    if row is None:
        return None
    pinned = row.selected_model
    return ModelConnection(row.provider, row.secret_ref, row.status, id=row.id, account_id=row.account_id,
                           selected_model=pinned["id"] if pinned is not None else None,
                           selected_profile=ModelProfile.model_validate(pinned["profile"]) if pinned is not None else None)
