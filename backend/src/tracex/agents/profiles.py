"""Specialist profiles (Blueprint 04, "Agents" and "Specialist profile specifications").

A profile is data reviewed like code: objective, versioned prompt, schemas, the read functions it may use, scope, limits,
activation, stopping and fallback. Profiles live in ``profiles/<key>/profile.json`` next to their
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

from tracex.seam import (
    AGENT_ID_PATTERN,
    OUTPUT_SCHEMAS,
    READ_FUNCTIONS,
    STOP_REASONS,
    Activation,
    AgentProfile,
    ModelNeeds,
    ProfileLimits,
)

#: The names this module used to define and now re-exports from the seam, so every existing importer
#: keeps them.
__all__ = [
    "AGENT_ID_PATTERN",
    "OUTPUT_SCHEMAS",
    "READ_FUNCTIONS",
    "STOP_REASONS",
    "Activation",
    "AgentProfile",
    "ModelNeeds",
    "ProfileLimits",
]

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"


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
