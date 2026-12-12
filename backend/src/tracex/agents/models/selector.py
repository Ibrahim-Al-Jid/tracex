"""Load the server-owned catalogue of models and generation defaults."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, TypeAdapter

from tracex.core.contract import Contract
from tracex.core.limits import repo_root
from tracex.core.model_contracts import GenerationRequest, ModelProfile


class ProviderProfile(Contract):
    models: dict[str, ModelProfile] = Field(min_length=1)
    capability: dict[str, bool | int] = Field(default_factory=dict)


class ModelSelector:
    def __init__(self, profiles: dict[str, ProviderProfile]) -> None:
        openrouter = profiles.get("openrouter")
        if openrouter is not None and any(not profile.openrouter_upstream for profile in openrouter.models.values()):
            raise ValueError("OpenRouter models require a configured upstream.")
        self.profiles = profiles

    def select(self, request: GenerationRequest, pinned: ModelProfile | None = None) -> tuple[str, ModelProfile, int, float, float | None]:
        models = self.profiles[request.provider].models
        model = request.model if request.model is not None else next(iter(models))
        profile = pinned if pinned is not None else models[model]
        limit = request.max_output_tokens if request.max_output_tokens is not None else profile.max_output_tokens
        temperature = request.temperature if request.temperature is not None else profile.temperature
        if limit > profile.max_output_tokens or (temperature is not None and not profile.allow_temperature):
            raise ValueError("Generation parameters exceed the configured model profile.")
        return model, profile, limit, min(request.timeout_seconds or profile.timeout_seconds, profile.timeout_seconds), temperature

    @classmethod
    def load(cls, path: Path | None = None) -> ModelSelector:
        target = path or repo_root() / "configs" / "model-profiles.json"
        return cls(TypeAdapter(dict[str, ProviderProfile]).validate_json(target.read_text(encoding="utf-8")))
