"""Discover text models with the account's provider credentials."""

import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from tracex.intelligence.models.providers import (
    AnthropicProvider,
    GeminiProvider,
    MalformedResponse,
    OpenAIProvider,
    OpenRouterProvider,
    Provider,
)
from tracex.intelligence.models.selector import ModelProfile

log = logging.getLogger(__name__)


async def discover(adapter: Provider, key: str, timeout: float, defaults: ModelProfile) -> dict[str, ModelProfile] | None:
    base = ModelProfile(max_output_tokens=defaults.max_output_tokens, timeout_seconds=defaults.timeout_seconds,
                        allow_temperature=False)
    if isinstance(adapter, OpenRouterProvider):
        params = {"input_modalities": "text", "output_modalities": "text"}
        if adapter.require_zero_data_retention:
            params["zdr"] = "true"
        async with adapter.client(key, timeout) as client:
            response = await client.get("models", params=params)
            response.raise_for_status()
            items = response.json()["data"]
        if not isinstance(items, list):
            raise MalformedResponse
        profiles = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            model = item.get("id")
            architecture = item.get("architecture") or {}
            if (not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:-]+", model)
                    or len(model) > 200 or "text" not in (architecture.get("input_modalities") or [])
                    or "text" not in (architecture.get("output_modalities") or [])
                    or model in {"openrouter/auto", "openrouter/free"}):
                continue
            profiles[model] = priced(base, item.get("pricing"), model)
        return profiles
    if isinstance(adapter, OpenAIProvider):
        async with adapter.client(key, timeout) as client:
            models = [m.id async for m in client.models.list() if
                      re.fullmatch(r"(?:gpt-(?:[45][\w.-]*|oss-[\w.-]+)|o[134][\w.-]*)", m.id)
                      and not re.search(r"audio|realtime|transcri|tts|search|image", m.id)]
    elif isinstance(adapter, AnthropicProvider):
        async with adapter.client(key, timeout) as client:
            models = [m.id async for m in client.models.list() if m.id.startswith("claude-")]
    elif isinstance(adapter, GeminiProvider):
        async with adapter.client(key, timeout).aio as client:
            pager = await client.models.list()
            models = [m.name.removeprefix("models/") async for m in pager if m.name
                      and m.name.startswith("models/gemini-") and "generateContent" in (m.supported_actions or [])
                      and not re.search(r"image|tts|audio|live|robotics", m.name)]
    else:
        return None
    return {model: base for model in models if 0 < len(model) <= 200}


def priced(profile: ModelProfile, pricing: Any, model: str = "") -> ModelProfile:
    """The profile with the provider's own per-token rates, or the unpriced profile when the listing cannot be trusted.

    A listing that names a charge per request, a negative or non-finite rate, or no usable rate leaves the model
    unpriced, so its calls record no cost. A listing that carried pricing and was refused says so in the log: the
    model is still offered, and a reader of the usage table should be able to find out why it shows no cost.
    """
    if not isinstance(pricing, dict):
        return profile
    try:
        prompt = Decimal(str(pricing["prompt"]))
        completion = Decimal(str(pricing["completion"]))
        request = Decimal(str(pricing.get("request", 0)))
    except (KeyError, InvalidOperation):
        log.warning("Model %s is left unpriced: its listing has no readable prompt and completion rates", model)
        return profile
    if not all(price.is_finite() and price >= 0 for price in (prompt, completion, request)):
        log.warning("Model %s is left unpriced: its listing carries a negative or non-finite rate", model)
        return profile
    if request != 0:
        log.warning("Model %s is left unpriced: its listing charges per request, which the cost record does not carry", model)
        return profile
    return profile.model_copy(update={"input_cost_per_million_tokens": prompt * 1_000_000,
                                      "output_cost_per_million_tokens": completion * 1_000_000})
