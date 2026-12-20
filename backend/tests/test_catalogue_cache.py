"""IMP-34: a connection's provider model list is reused for a short while.

Creating a scan is a database write that also waited on the provider's model list, so a slow provider made Start review
slow, and the route already accepted a repeated provider call on every idempotent replay. The list is cached per
connection for a short time; the pinned-profile fallback for an unreachable provider is unchanged.
"""

from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from tests.test_model_gateway import CONNECTION, MODEL  # noqa: F401  (the harness's own connection)

from tracex.agents.models import gateway as gateway_module
from tracex.agents.models.selector import ModelSelector
from tracex.core.limits import load_limits


def counting(monkeypatch, *, result=None, raises=None):  # noqa: ANN001, ANN201
    calls: list[str] = []

    async def discover(_adapter, _key, _timeout, _model):
        calls.append("call")
        if raises is not None:
            raise raises
        return result

    monkeypatch.setattr(gateway_module, "discover", discover)
    return calls


def build(ttl: float | None = None):  # noqa: ANN201
    adapter = SimpleNamespace(id="openai", remote_token_count=True, verify=AsyncMock(),
                              count_tokens=AsyncMock(return_value=10), generate=AsyncMock())
    secrets = Mock()
    secrets.get.return_value = "sk-test"
    kwargs = {} if ttl is None else {"catalogue_ttl_seconds": ttl}
    return gateway_module.ModelGateway(ModelSelector.load(), secrets, load_limits(), [adapter], **kwargs)


def test_the_provider_is_asked_once_for_two_lookups(monkeypatch):  # noqa: ANN001
    calls = counting(monkeypatch)
    model_gateway = build()
    first = asyncio.run(model_gateway.catalogue(CONNECTION))
    second = asyncio.run(model_gateway.catalogue(CONNECTION))
    assert calls == ["call"] and first == second and MODEL in first


def test_the_list_is_read_again_once_the_window_closes(monkeypatch):  # noqa: ANN001
    calls = counting(monkeypatch)
    model_gateway = build(ttl=0.0)
    asyncio.run(model_gateway.catalogue(CONNECTION))
    asyncio.run(model_gateway.catalogue(CONNECTION))
    assert calls == ["call", "call"]


def test_a_failure_is_not_cached(monkeypatch):  # noqa: ANN001
    from tracex.core.errors import Unavailable

    calls = counting(monkeypatch, raises=RuntimeError("provider down"))
    model_gateway = build()
    for _ in range(2):
        with contextlib.suppress(Unavailable):
            asyncio.run(model_gateway.catalogue(CONNECTION))
    assert calls == ["call", "call"], "a failed lookup was remembered as if it were an answer"
