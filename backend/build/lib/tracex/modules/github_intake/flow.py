"""The GitHub install flow's own rules, kept out of the route module that serves it.

A browser walks this flow, so every outcome is a redirect to a screen that can show a reason. Two of the rules here are
security decisions rather than plumbing: the state a session is issued is random and only its hash is stored, and it is
spent the moment a callback arrives, so a callback that comes back twice finds nothing to match and registers nothing
twice. Keeping them here lets the route read as a sequence of steps instead of a place where the rules are written.
"""

from __future__ import annotations

import hmac
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import Connection, text

from tracex.core.errors import Unavailable
from tracex.core.ids import new_token
from tracex.core.settings import Settings
from tracex.security.session_policy import hash_token

#: Where GitHub takes an install. The App's Setup URL is set to the callback path below, so the browser comes back to
#: this API rather than to a page that has to be maintained by hand.
GITHUB_INSTALL_URL = "https://github.com/apps/{slug}/installations/new"
INSTALL_CALLBACK_PATH = "/v1/github/install/callback"
#: How long a started install stays usable. A browser left open for longer comes back to an expired state, not to a
#: connection nobody is watching for.
INSTALL_STATE_TTL_SECONDS = 10 * 60

#: The reason a callback carries when the state it brought is not the one this session was issued.
STATE_INVALID = "github_install_state_invalid"


def web_base(settings: Settings) -> str:
    """The origin the browser is sent back to: the app's own, which is the first allowed origin."""
    origins = settings.allowed_origins
    if not origins:
        raise Unavailable("No web origin is configured, so there is nowhere to send the browser back to.")
    return origins[0].rstrip("/")


def intake_url(base: str, project_id: Any, *, connection_id: str | None = None, error: str | None = None) -> str:
    """The intake screen the flow came from, saying either which connection was made or why none was."""
    path = f"/projects/{project_id}/intake" if project_id is not None else "/settings/github"
    if connection_id is not None:
        return f"{base}{path}?" + urlencode({"github_connection": connection_id})
    if error is not None:
        return f"{base}{path}?" + urlencode({"github_error": error})
    return f"{base}{path}"


def save_state(conn: Connection, *, session_id: Any, project_id: Any, now: Any, phase: str = "",
               installation_id: str | None = None) -> str:
    """Issue a state for this session and keep only its hash, with the screen to come back to.

    ``installation_id`` travels inside the state rather than in a column: GitHub sends it on the install callback and not
    on the OAuth one, and the leg that needs it is the OAuth one. The whole state is hashed and compared as before, so
    carrying it costs no schema change and cannot be forged any more than the token could.
    """
    state = phase + (f"{installation_id}." if installation_id else "") + new_token(32)
    conn.execute(
        text("UPDATE sessions SET github_install_state_hash=:h, github_install_project_id=CAST(:p AS uuid), "
             "github_install_started_at=:n WHERE id=:s"),
        {"h": hash_token(state), "p": project_id, "n": now, "s": session_id})
    return state


def take_state(conn: Connection, *, session_id: Any, state: str, now: Any) -> tuple[Any, str | None]:
    """Spend the state this session holds and say whether the one that came back is it.

    The row is read under a lock and the three columns are cleared before anything is compared, so a second callback
    finds nothing to match. The project id comes back either way: the screen it names is where a refusal is shown.
    """
    row = conn.execute(
        text("SELECT github_install_state_hash, github_install_project_id, github_install_started_at "
             "FROM sessions WHERE id=:s FOR UPDATE"), {"s": session_id}).one()
    stored, project_id, started = (row.github_install_state_hash, row.github_install_project_id,
                                   row.github_install_started_at)
    conn.execute(
        text("UPDATE sessions SET github_install_state_hash=NULL, github_install_project_id=NULL, "
             "github_install_started_at=NULL WHERE id=:s"), {"s": session_id})
    if (not stored or started is None or not hmac.compare_digest(stored, hash_token(state))
            or (now - started).total_seconds() > INSTALL_STATE_TTL_SECONDS):
        return project_id, STATE_INVALID
    return project_id, None


def installation_from_state(state: str) -> str | None:
    """The installation id a state this flow issued carries, or None when it carries none."""
    _, _, rest = state.partition(".")
    head, _, _ = rest.partition(".")
    return head if head.isdigit() else None
