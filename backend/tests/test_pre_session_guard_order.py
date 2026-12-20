"""ERR-29: the pre-session guard runs before the body is validated, because it is a dependency.

The guard's own docstring promised that a refused caller never reaches a password comparison or a database read. It was
called from the handler body, and FastAPI validates the endpoint's parameters before the handler runs, so a malformed
body was answered 422 with no Origin check and without spending a rate-limit token. These tests send a body that cannot
validate and a refused Origin, and require the refusal.
"""

from __future__ import annotations

import pytest
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET  # noqa: F401  (the fixture's own constants)

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import make_engine

MALFORMED = {"password": "x" * 2000}  # past the field's max_length: the body cannot validate


@pytest.fixture()
def client(migrated_url):  # noqa: ANN001, ANN201
    eng = make_engine(migrated_url)
    app = create_app(eng, Settings(session_secret=SECRET, allowed_origins=["https://allowed.test"]), load_limits())
    yield KeyedClient(app, base_url="https://allowed.test", raise_server_exceptions=False)
    eng.dispose()


@pytest.mark.parametrize("path", ["/auth/login", "/auth/register", "/auth/password-reset/request",
                                  "/auth/password-reset/confirm"])
def test_a_refused_origin_is_answered_before_a_malformed_body(client, path):  # noqa: ANN001
    refused = client.post(path, json=MALFORMED, headers={"Origin": "https://elsewhere.test"})
    assert refused.status_code == 403, refused.text
    assert "origin" in refused.json()["message"].lower()


def test_a_body_that_cannot_validate_is_still_answered_422_when_the_origin_is_allowed(client):  # noqa: ANN001
    """The guard runs first, not instead: an allowed caller with a bad body gets the validation error."""
    allowed = client.post("/auth/login", json=MALFORMED, headers={"Origin": "https://allowed.test"})
    assert allowed.status_code == 422, allowed.text
