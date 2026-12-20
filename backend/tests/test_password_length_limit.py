"""IMP-41: the request model's password bound is the deployment's effective maximum.

The models allowed 1024 characters while the policy refused anything past the configured maximum, so a 200-character
password passed validation and came back as `weak_password`, which reads as a weak password rather than an over-long one.
The bound now comes from the same setting the policy reads, so the two are one number at whatever the deployment sets.
"""

from __future__ import annotations

import pytest
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.database.session import make_engine

DEFAULT_MAXIMUM = Settings(session_secret=SECRET, allowed_origins=[ORIGIN]).password_max_length


def app_for(migrated_url, maximum: int | None):  # noqa: ANN001, ANN201
    eng = make_engine(migrated_url)
    overrides = {} if maximum is None else {"password_max_length": maximum}
    app = create_app(eng, Settings(session_secret=SECRET, allowed_origins=[ORIGIN], **overrides), load_limits())
    return eng, KeyedClient(app, base_url=ORIGIN, raise_server_exceptions=False)


@pytest.fixture()
def default_app(migrated_url):  # noqa: ANN001
    eng, http = app_for(migrated_url, None)
    yield http, DEFAULT_MAXIMUM
    eng.dispose()


@pytest.fixture()
def small_app(migrated_url):  # noqa: ANN001
    """A deployment that configures a lower maximum than the default."""
    eng, http = app_for(migrated_url, 64)
    yield http, 64
    eng.dispose()


def register(http, password: str, email: str = "p@x.test"):  # noqa: ANN001, ANN201
    return http.post("/auth/register", json={"email": email, "password": password}, headers={"Origin": ORIGIN})


def test_a_password_past_the_configured_maximum_is_a_field_error(default_app):  # noqa: ANN001
    http, maximum = default_app
    answer = register(http, "p" * (maximum + 1))
    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] != "weak_password", "an over-long password is still being answered as a weak one"


def test_a_password_exactly_at_the_maximum_is_accepted(default_app):  # noqa: ANN001
    http, maximum = default_app
    assert register(http, "p" * maximum).status_code == 201


def test_a_lower_configured_maximum_bounds_the_field_too(small_app):  # noqa: ANN001
    """The effective maximum, not a fixed ceiling: 100 characters is over a deployment configured at 64."""
    http, _maximum = small_app
    answer = register(http, "p" * 100)
    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] != "weak_password"


def test_at_and_over_a_lower_configured_maximum(small_app):  # noqa: ANN001
    http, maximum = small_app
    assert register(http, "p" * maximum, email="at@x.test").status_code == 201
    over = register(http, "p" * (maximum + 1), email="over@x.test")
    assert over.status_code == 422 and over.json()["code"] != "weak_password"


def test_a_short_password_is_still_the_policy_s_weak_password(default_app):  # noqa: ANN001
    """The minimum stays in the policy: a password under it is weak, and says so."""
    http, _maximum = default_app
    answer = register(http, "short")
    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] == "weak_password"
