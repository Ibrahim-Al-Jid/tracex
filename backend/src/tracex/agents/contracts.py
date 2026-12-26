"""CTR-022 AgentMessage: what crosses between a specialist and the orchestrator.

Model output is untrusted data. It is parsed against these schemas and nothing else: unknown fields are an error, every
string is bounded, and references have a fixed shape. A candidate says where (a locator the application then checks
against the context it actually sent) and why; it has no publication authority, which is decided by validation.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import Field

from tracex.core.contract import Contract
from tracex.seam import (
    REF_PATTERN,
    WEAKNESS_PATTERN,
    AgentCandidate,
    Interpretation,
    Ref,
    ReviewerOutput,
    SpanLocator,
    SpecialistOutput,
    Text,
)

#: The names this module used to define and now re-exports from the seam, so every existing importer keeps them.
__all__ = [
    "REF_PATTERN",
    "WEAKNESS_PATTERN",
    "AgentCandidate",
    "Interpretation",
    "Ref",
    "ReviewerOutput",
    "SpanLocator",
    "SpecialistOutput",
    "Text",
]


class AgentUsage(Contract):
    model_calls: int = Field(ge=0)
    charged_tokens: int = Field(ge=0)


class AgentMessage(Contract):
    """The handoff record for one task: who, for what, with which evidence, and what came back.

    It carries evidence references and the validated output, never a prompt, a source excerpt or a credential.
    """

    run_id: UUID
    project_id: UUID
    task_id: str = Field(min_length=1, max_length=100)
    scope_id: UUID
    agent_id: str = Field(pattern=r"^AGT-\d{3}$")
    profile_version: str
    evidence_refs: tuple[Ref, ...]
    allowed_capabilities: tuple[str, ...]
    output: SpecialistOutput | ReviewerOutput | None
    usage: AgentUsage
