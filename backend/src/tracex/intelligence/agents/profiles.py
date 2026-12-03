"""Specialist profiles (Blueprint 04, "Agents" and "Specialist profile specifications").

A profile is data reviewed like code: objective, versioned prompt, schemas, the read functions it may use, scope, limits,
activation, stopping, fallback and evaluation cohort. Profiles live in ``profiles/<key>/profile.json`` next to their
``prompt.md``. There is one profile per role, never one per weakness.

Two things are checked when profiles load, so a change cannot slip in unreviewed:
* the prompt file must hash to the ``prompt_sha256`` the profile records, so editing a prompt means editing the profile;
* every read function must be one of ``READ_FUNCTIONS``. Writing, network and shell are not on that list, and neither
  is anything that lets a model pick its own tool or model.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from tracex.intelligence.models.contracts import Contract

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"

#: What a profile may be given. These are context sections the application assembles and bounds; the model never calls
#: them. Nothing here writes, reaches the network, or runs project code.
READ_FUNCTIONS: frozenset[str] = frozenset({
    "evidence_lookup", "source_span", "rule_lookup", "weakness_lookup", "symbol_lookup", "package_lookup", "advisory_lookup",
})
STOP_REASONS: frozenset[str] = frozenset({"completion", "insufficient_evidence", "deadline", "cancellation", "budget_exhausted"})
OUTPUT_SCHEMAS: frozenset[str] = frozenset({"specialist-output-1", "reviewer-output-1"})
AGENT_ID_PATTERN = r"^AGT-\d{3}$"


class ModelNeeds(Contract):
    structured_output: bool
    max_context_tokens: int = Field(ge=500, le=100_000)
    max_output_tokens: int = Field(ge=64, le=2048)


class Activation(Contract):
    needs: Literal["assigned_observations", "unresolved_candidate"]
    min_observations: int = Field(ge=1)


class ProfileLimits(Contract):
    may_propose_candidates: bool
    max_candidates: int = Field(ge=0, le=20)
    max_interpretations: int = Field(ge=0, le=50)
    context_lines: int = Field(ge=0, le=100)
    max_repair_attempts: int = Field(ge=0, le=1)  # Blueprint 04: one schema-repair attempt, never more


class AgentProfile(Contract):
    id: str = Field(pattern=AGENT_ID_PATTERN)
    key: str = Field(pattern=r"^[a-z][a-z_]*$")
    display_name: str = Field(min_length=3, max_length=60)
    version: str = Field(min_length=1, max_length=20)
    release: str
    owner: str
    role: Literal["specialist", "reviewer"]
    objective: str = Field(min_length=10)
    input_schema: str
    output_schema: str
    scope: Literal["source_snapshot"]
    owns_tools: tuple[str, ...]
    allowed_reads: tuple[str, ...] = Field(min_length=1)
    model: ModelNeeds
    activation: Activation
    limits: ProfileLimits
    stopping: tuple[str, ...] = Field(min_length=1)
    fallback: str = Field(min_length=5)
    evaluation_cohort: str = Field(min_length=5)
    prompt_file: str
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt: str = Field(default="", repr=False)

    @model_validator(mode="after")
    def check_profile(self) -> AgentProfile:
        bad = sorted(set(self.allowed_reads) - READ_FUNCTIONS)
        if bad:
            raise ValueError(f"{self.id}: read functions not allowed: {bad}")
        if len(set(self.allowed_reads)) != len(self.allowed_reads):
            raise ValueError(f"{self.id}: duplicate read function")
        if set(self.stopping) - STOP_REASONS:
            raise ValueError(f"{self.id}: unknown stopping reason")
        if self.output_schema not in OUTPUT_SCHEMAS:
            raise ValueError(f"{self.id}: unknown output schema")
        if self.role == "reviewer" and (self.limits.may_propose_candidates or self.owns_tools):
            raise ValueError(f"{self.id}: a reviewer proposes nothing and owns no tool output")
        if not self.limits.may_propose_candidates and self.limits.max_candidates:
            raise ValueError(f"{self.id}: max_candidates set on a profile that may not propose candidates")
        if not self.model.structured_output:
            raise ValueError(f"{self.id}: every profile needs structured output")
        return self

    @property
    def profile_version(self) -> str:
        """What a run records: the profile, its version and the start of the prompt hash it ran with."""
        return f"{self.id}@{self.version}+{self.prompt_sha256[:8]}"

    def reads(self, name: str) -> bool:
        return name in self.allowed_reads


class ProfileError(Exception):
    """A profile that does not load. Raised at start-up and in CI, never during a review."""


def load_profile(directory: Path) -> AgentProfile:
    try:
        doc = json.loads((directory / "profile.json").read_text(encoding="utf-8"))
        prompt_bytes = (directory / str(doc.get("prompt_file", "prompt.md"))).read_bytes()
    except (OSError, ValueError) as exc:
        raise ProfileError(f"{directory.name}: cannot read profile ({type(exc).__name__})") from exc
    if hashlib.sha256(prompt_bytes).hexdigest() != doc.get("prompt_sha256"):
        raise ProfileError(f"{directory.name}: the prompt no longer matches prompt_sha256; update the profile with the prompt")
    try:
        return AgentProfile.model_validate({**doc, "prompt": prompt_bytes.decode("utf-8")})
    except ValueError as exc:  # pydantic's ValidationError is a ValueError; the message names the rule, never the file text
        raise ProfileError(f"{directory.name}: profile rejected ({exc.__class__.__name__})") from exc


@lru_cache(maxsize=4)
def _load_all(root: str) -> dict[str, AgentProfile]:
    out: dict[str, AgentProfile] = {}
    for d in sorted(Path(root).iterdir()):
        if not d.is_dir():
            continue
        profile = load_profile(d)
        if profile.id in out:
            raise ProfileError(f"{profile.id}: defined twice")
        if d.name != profile.key:
            raise ProfileError(f"{d.name}: directory name must equal the profile key {profile.key}")
        out[profile.id] = profile
    owners: dict[str, str] = {}
    for p in out.values():
        for tool in p.owns_tools:
            if tool in owners:
                raise ProfileError(f"tool {tool} is owned by both {owners[tool]} and {p.id}")
            owners[tool] = p.id
    return out


def load_profiles(root: Path | None = None) -> dict[str, AgentProfile]:
    """All profiles by agent id. Raises ``ProfileError`` for any that is malformed, duplicated or has a drifted prompt."""
    return dict(_load_all(str(root or PROFILES_DIR)))


def owner_of_tool(profiles: dict[str, AgentProfile], tool_id: str) -> AgentProfile | None:
    """The one specialist that owns a tool's observations (TRX-18: the lead assigns evidence to its owning specialist)."""
    return next((p for p in profiles.values() if tool_id in p.owns_tools), None)
