"""A url asset is a record, not a target (E1.1, REQ-011, Blueprint 01).

The design says a URL registers an asset and nothing more: no request is made to it, ever. That is not a property a
reader can see in a code path that simply does not call a client - a later change can add one and nothing would notice -
so these tests bind every HTTP client the backend can reach through and fail on the first call.

The identifier here is an address, which is what the request model now requires of a ``url`` asset (see
``test_url_asset_rule``). What is proven below is that having an address changes nothing about how it is treated: it is
stored as text and never requested.
"""

from __future__ import annotations

import http.client
import urllib.request
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from helpers import make_world
from tracex.core.errors import Conflict
from tracex.modules.assets import service as assets

try:  # the model layer talks to two client builds, so both are bound when the second one is installed
    import httpx2
except ImportError:  # pragma: no cover - a declared dependency, and this keeps the file importable without it
    httpx2 = None  # type: ignore[assignment]

#: The identifier a url asset is given. An address, kept as data: nothing in this file ever asks for it.
IDENTIFIER = "https://api.example.com/v1/openapi.json"


class Recorder:
    """Stands in for a client's send: it records the attempt and fails the test that made it."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(repr(args[:2]))
        raise AssertionError(f"a request left the process: {args[:2]!r}")


@pytest.fixture
def outbound(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """Bind every way this process could send an HTTP request, and hand back the record of what was tried."""
    recorder = Recorder()
    bound: list[tuple[Any, str]] = [
        (httpx.Client, "send"),
        (httpx.AsyncClient, "send"),
        (http.client.HTTPConnection, "request"),
        (urllib.request, "urlopen"),
    ]
    if httpx2 is not None:
        bound += [(httpx2.Client, "send"), (httpx2.AsyncClient, "send")]
    for owner, name in bound:
        monkeypatch.setattr(owner, name, recorder)
    return recorder


def test_creating_a_url_asset_sends_no_request_and_records_the_identifier_it_was_given(engine: Engine,
                                                                                     outbound: Recorder) -> None:
    world = make_world(engine)
    with engine.begin() as c:
        made = assets.create(c, project_id=world["project_id"], identifier=IDENTIFIER, kind="url")
    with engine.begin() as c:
        read = assets.owned(c, project_id=world["project_id"], asset_id=str(made.asset_id))
    assert made.kind == "url"
    assert read.identifier == IDENTIFIER
    assert outbound.calls == []


def test_listing_and_declaring_a_url_asset_sends_no_request_either(engine: Engine, outbound: Recorder) -> None:
    world = make_world(engine)
    with engine.begin() as c:
        made = assets.create(c, project_id=world["project_id"], identifier=IDENTIFIER, kind="url")
        assets.declare(c, project_id=world["project_id"], asset_id=str(made.asset_id), exposure="internal",
                       criticality="high", actor_id=world["account_id"])
        rows, _cursor = assets.page(c, project_id=world["project_id"], size=10, cursor=None, secret=b"k" * 32)
    assert [row.identifier for row in rows if row.kind == "url"] == [IDENTIFIER]
    assert outbound.calls == []


def test_two_url_assets_under_one_identifier_are_a_conflict(engine: Engine, outbound: Recorder) -> None:
    world = make_world(engine)
    with engine.begin() as c:
        assets.create(c, project_id=world["project_id"], identifier=IDENTIFIER, kind="url")
    with engine.begin() as c, pytest.raises(Conflict):
        assets.create(c, project_id=world["project_id"], identifier=IDENTIFIER, kind="url")
    with engine.begin() as c:
        written = c.execute(text("SELECT count(*) FROM assets WHERE project_id=:p AND kind='url'"),
                            {"p": world["project_id"]}).scalar_one()
    assert written == 1
    assert outbound.calls == []
