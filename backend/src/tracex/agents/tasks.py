"""The unit of specialist work: a task is a set of evidence items assigned to one profile by the Analysis Lead."""

from __future__ import annotations

from tracex.seam import (
    AgentTask,
    EvidenceItem,
    evidence_ref,
)

#: The names this module used to define and now re-exports from the seam, so every existing importer
#: keeps them.
__all__ = [
    "AgentTask",
    "EvidenceItem",
    "evidence_ref",
]




