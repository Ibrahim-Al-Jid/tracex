"""The unit of specialist work: a task is a set of evidence items assigned to one profile by the Analysis Lead."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


def evidence_ref(weakness_id: str, rule_id: str, locator: Mapping[str, Any]) -> str:
    """A short stable reference for one observation: the only handle a model has on evidence.

    It is derived from the observation itself (weakness, rule and locator), so the same observation has the same
    reference in every run, and a reference the application did not hand out can be recognised and refused.
    """
    body = json.dumps([weakness_id, rule_id, dict(locator)], sort_keys=True, separators=(",", ":"))
    return "E-" + hashlib.sha256(body.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class EvidenceItem:
    """One static observation as a specialist is allowed to see it: no source text, only where and what."""

    ref: str
    kind: str  # rule_match | dependency_advisory | declared_policy | declared_link
    rule_id: str
    #: The weakness this evidence is about, or ``None`` when it is a declaration: a policy version or a link between two
    #: artifact versions is something the owner stated, not a finding about a weakness, and giving it an id would put a
    #: value in a field whose meaning is "which weakness this is". Its own reference carries it instead.
    weakness_id: str | None
    capability_id: str | None
    locator: Mapping[str, Any]
    payload: Mapping[str, Any]

    @property
    def path(self) -> str:
        return str(self.locator["path"])


@dataclass(frozen=True)
class AgentTask:
    """One specialist task, as the Analysis Lead plans it (CTR-020: stable id, typed input references, budget share)."""

    task_id: str
    agent_id: str
    items: tuple[EvidenceItem, ...]
    allowed_capabilities: tuple[str, ...]
    max_calls: int  # this task's share of the review's model calls
    max_tokens: int  # this task's share of the review's token budget

    @property
    def weaknesses(self) -> frozenset[str]:
        """The real weaknesses this task carries: a declaration contributes none, so the set never holds ``None``.

        Everything that reads this set asks a registry about its members, so a declaration in it would be a lookup for a
        weakness that does not exist. A task of declarations alone has an empty set, which is the truth about it.
        """
        return frozenset(i.weakness_id for i in self.items if i.weakness_id is not None)

    @property
    def refs(self) -> tuple[str, ...]:
        return tuple(i.ref for i in self.items)
