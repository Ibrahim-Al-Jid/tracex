"""Load the server-owned catalogue of models and generation defaults."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from tracex.core.limits import repo_root
from tracex.intelligence.models.contracts import Contract, GenerationRequest


class ModelProfile(Contract):
    max_output_tokens: int = Field(ge=16)
    timeout_seconds: float = Field(gt=0, le=120)
    temperature: float | None = Field(default=None, ge=0, le=1)
    allow_temperature: bool = True
    openrouter_upstream: str | None = Field(default=None, min_length=1, max_length=100)
    thinking_budget: int | None = Field(default=None, ge=0)
    thinking_level: Literal["MINIMAL", "LOW", "MEDIUM", "HIGH"] | None = None

    @model_validator(mode="after")
    def validate_options(self) -> Self:
        if self.thinking_budget is not None and self.thinking_level is not None:
            raise ValueError("Set a thinking level or a token allowance, but not both.")
        return self


class ProviderProfile(Contract):
    models: dict[str, ModelProfile] = Field(min_length=1)
    capability: dict[str, bool | int] = Field(default_factory=dict)


class ModelSelector:
    def __init__(self, profiles: dict[str, ProviderProfile]) -> None:
        openrouter = profiles.get("openrouter")
        if openrouter is not None and any(not profile.openrouter_upstream for profile in openrouter.models.values()):
            raise ValueError("OpenRouter models require a configured upstream.")
        self.profiles = profiles

    def select(self, request: GenerationRequest) -> tuple[str, ModelProfile, int, float, float | None]:
        models = self.profiles[request.provider].models
        model = request.model if request.model is not None else next(iter(models))
        profile = models[model]
        limit = request.max_output_tokens if request.max_output_tokens is not None else profile.max_output_tokens
        temperature = request.temperature if request.temperature is not None else profile.temperature
        if limit > profile.max_output_tokens or (temperature is not None and not profile.allow_temperature):
            raise ValueError("Generation parameters exceed the configured model profile.")
        return model, profile, limit, min(request.timeout_seconds or profile.timeout_seconds, profile.timeout_seconds), temperature

    @classmethod
    def load(cls, path: Path | None = None) -> ModelSelector:
        target = path or repo_root() / "configs" / "model-profiles.json"
        return cls(TypeAdapter(dict[str, ProviderProfile]).validate_json(target.read_text(encoding="utf-8")))
