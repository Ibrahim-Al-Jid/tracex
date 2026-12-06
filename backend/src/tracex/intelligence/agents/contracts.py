"""CTR-022 AgentMessage: what crosses between a specialist and the orchestrator.

Model output is untrusted data. It is parsed against these schemas and nothing else: unknown fields are an error, every
string is bounded, and references have a fixed shape. A candidate says where (a locator the application then checks
against the context it actually sent) and why; it has no publication authority, which is decided by validation.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, Field, model_validator

from tracex.intelligence.models.contracts import Contract

REF_PATTERN = r"^E-[0-9a-f]{12}$"
WEAKNESS_PATTERN = r"^WK-\d{3}$"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(value: str) -> str:
    """Model text is shown to people: control characters are refused rather than rewritten."""
    if _CONTROL.search(value):
        raise ValueError("control characters are not allowed")
    return value.strip()


Text = Annotated[str, AfterValidator(_clean)]
Ref = Annotated[str, Field(pattern=REF_PATTERN)]


class SpanLocator(Contract):
    path: str = Field(min_length=1, max_length=500)
    start_line: int = Field(ge=1, le=10_000_000)
    end_line: int = Field(ge=1, le=10_000_000)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line is before start_line")
        return self


class AgentCandidate(Contract):
    weakness_id: str = Field(pattern=WEAKNESS_PATTERN)
    claim: Text = Field(min_length=3, max_length=400)
    evidence_refs: tuple[Ref, ...] = Field(min_length=1, max_length=8)
    locator: SpanLocator
    rationale: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)


class Interpretation(Contract):
    evidence_ref: Ref
    text: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)


class SpecialistOutput(Contract):
    """``specialist-output-1``: what AGT-001 and AGT-002 answer."""

    disposition: Literal["candidates", "abstain"]
    candidates: tuple[AgentCandidate, ...] = Field(default=(), max_length=20)
    interpretations: tuple[Interpretation, ...] = Field(default=(), max_length=50)
    rationale: Text = Field(default="", max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        # An abstention is "I have no candidate to propose", not "I have nothing to say". What the specialist read in
        # the context - that an observation looks real, and what the surrounding lines do not show - is exactly the
        # context the rest of the run attaches to the deterministic findings, so an abstention may carry it. Candidates
        # are still refused: proposing one is the other disposition.
        if self.disposition == "abstain" and self.candidates:
            raise ValueError("an abstention carries no candidates")
        if self.disposition == "candidates" and not (self.candidates or self.interpretations):
            raise ValueError("a disposition of candidates carries at least one candidate or interpretation")
        return self


class PredicateAssessment(Contract):
    predicate: Text = Field(min_length=1, max_length=200)
    assessment: Literal["pass", "fail", "unknown"]
    note: Text = Field(default="", max_length=300)


class ReviewerOutput(Contract):
    """``reviewer-output-1``: what AGT-003 answers for one candidate."""

    verdict: Literal["supports", "contradicts", "uncertain"]
    predicate_assessments: tuple[PredicateAssessment, ...] = Field(default=(), max_length=8)
    rationale: Text = Field(min_length=3, max_length=800)
    limitations: tuple[Text, ...] = Field(default=(), max_length=5)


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
