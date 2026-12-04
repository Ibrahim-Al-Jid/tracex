"""Live: every model id in the committed catalogue is an id the provider itself serves.

The catalogue is curated by hand, so a typo, a renamed model or a retired one is invisible to the mocked suites: they
answer whatever the test scripts. This asks each provider for the list it serves and checks the catalogue's ids are in
it. It is the only check that the catalogue is not naming a model the provider does not have.

Skipped unless that provider's key is in the environment, exactly as ``test_model_gateway_live.py`` reads it::

    TRACEX_TEST_OPENAI_API_KEY=... TRACEX_TEST_ANTHROPIC_API_KEY=... \
    TRACEX_TEST_GEMINI_API_KEY=... TRACEX_TEST_OPENROUTER_API_KEY=... \
        python -m pytest tests/test_model_catalogue_live.py -q -rs

A run that passes for a provider proves its catalogue entry; ``-rs`` says which provider was skipped and why. The
listing costs one metadata request per provider and sends no prompt and no source code. What was checked without any
key is recorded in ``docs/foundation/live-checks.md``.
"""

from __future__ import annotations

import os

import httpx
import pytest

from tracex.intelligence.models.selector import ModelSelector

KEY_ENV = {
    "openai": "TRACEX_TEST_OPENAI_API_KEY",
    "anthropic": "TRACEX_TEST_ANTHROPIC_API_KEY",
    "gemini": "TRACEX_TEST_GEMINI_API_KEY",
    "openrouter": "TRACEX_TEST_OPENROUTER_API_KEY",
}


def _key(provider: str) -> str:
    key = os.environ.get(KEY_ENV[provider])
    if not key:
        pytest.skip(f"{KEY_ENV[provider]} is not set")
    return key


def _listed(provider: str, key: str) -> set[str]:
    """The model ids the provider serves, in the shape the catalogue uses."""
    if provider == "openai":
        from openai import OpenAI

        return {model.id for model in OpenAI(api_key=key, max_retries=0).models.list()}
    if provider == "anthropic":
        import anthropic

        return {model.id for model in anthropic.Anthropic(api_key=key, max_retries=0).models.list()}
    if provider == "gemini":
        from google import genai

        return {model.name.removeprefix("models/") for model in genai.Client(api_key=key).models.list()}
    if provider == "openrouter":
        response = httpx.get("https://openrouter.ai/api/v1/models", timeout=30,
                             headers={"Authorization": f"Bearer {key}"})
        response.raise_for_status()
        body = response.json()
        return {item["id"] for item in body["data"]}
    raise AssertionError(f"{provider} has no listing here")


@pytest.mark.parametrize("provider", sorted(KEY_ENV))
def test_the_catalogue_names_only_models_the_provider_serves(provider: str) -> None:
    key = _key(provider)
    listed = _listed(provider, key)
    assert listed, f"{provider} listed no models, so this check proved nothing"
    catalogue = sorted(ModelSelector.load().profiles[provider].models)
    missing = sorted(set(catalogue) - listed)
    assert missing == [], f"{provider} does not serve {missing}; it listed {len(listed)} models"
