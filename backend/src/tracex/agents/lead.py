"""The Analysis Lead: routing and budget shares, written as code (Blueprint 04, "Agents").

The lead is not an agent and has no model of its own. It reads the deterministic observations, hands each one to the
specialist that owns the tool that produced it, decides which specialist tasks run and which are skipped (with a reason),
and splits the review's model budget between them. It is pure: the same observations and limits give the same plan, and
nothing here calls a model, a tool or the database.

* Source and configuration observations go to AGT-001, dependency advisory matches to AGT-002 (TRX-18). A specialist with
  nothing assigned is skipped with a reason, never run on an empty list.
* A specialist whose checks had nothing to run on, for example the dependency checks without a lockfile, is skipped with
  the reason the plan recorded for that check.
* The conditional reviewer is planned later, from validation's own result, and draws on the share set aside here.
* Shares: a third of calls and tokens is reserved for the reviewer. The rest is split evenly over the planned specialist
  tasks, and whatever a finished task did not use is split over the tasks still to run, then over the reviewer. The
  gateway's shared budget stays the hard stop; a share only decides how far one task may go before it must stop.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tracex.agents.profiles import AgentProfile, owner_of_tool
from tracex.agents.tasks import AgentTask, EvidenceItem, evidence_ref
from tracex.deterministic.plan import ScanPlan

SKIP_NOTHING = "nothing_to_review"
SKIP_NO_INPUT = "no_supported_input"
SKIP_NO_MATCHES = "no_advisory_matches"


@dataclass(frozen=True)
class PlannedSkip:
    agent_id: str
    reason: str  # public reason code
    detail: str  # the plan's own words for it, shown in coverage


@dataclass(frozen=True)
class LeadPlan:
    tasks: tuple[AgentTask, ...]
    skips: tuple[PlannedSkip, ...]
    reviewer_calls: int
    reviewer_tokens: int


def evidence_item(obs: Mapping[str, Any]) -> EvidenceItem:
    cap = obs.get("capability") or {}
    return EvidenceItem(
        ref=evidence_ref(str(obs["weakness_id"]), str(obs["rule_id"]), obs["locator"]), kind=str(obs.get("kind", "rule_match")),
        rule_id=str(obs["rule_id"]), weakness_id=str(obs["weakness_id"]), capability_id=cap.get("id"),
        locator=dict(obs["locator"]), payload=dict(obs.get("payload") or {}),
    )


def split_budget(total_calls: int, total_tokens: int, tasks: int) -> tuple[int, int, int, int]:
    """(per-task calls, per-task tokens, reviewer calls, reviewer tokens) before any carry-over."""
    reviewer_calls, reviewer_tokens = total_calls // 3, total_tokens // 3
    pool_calls, pool_tokens = total_calls - reviewer_calls, total_tokens - reviewer_tokens
    n = max(tasks, 1)
    return pool_calls // n, pool_tokens // n, reviewer_calls, reviewer_tokens


def plan_tasks(run_id: str, scope: str, profiles: Mapping[str, AgentProfile], observations: Sequence[Mapping[str, Any]],
               plan: ScanPlan | None, capabilities: Mapping[str, Mapping[str, Any]], *, total_calls: int,
               total_tokens: int) -> LeadPlan:
    """Assign observations to owning specialists and decide which tasks run."""
    by_agent: dict[str, list[EvidenceItem]] = {}
    for obs in observations:
        cap = obs.get("capability")
        owner = owner_of_tool(dict(profiles), cap["tool_id"]) if cap else None
        if owner is not None and owner.role == "specialist":
            by_agent.setdefault(owner.id, []).append(evidence_item(obs))
    specialists = [p for p in sorted(profiles.values(), key=lambda p: p.id) if p.role == "specialist"]
    runnable = [p for p in specialists if len(by_agent.get(p.id, [])) >= p.activation.min_observations]
    calls, tokens, rev_calls, rev_tokens = split_budget(total_calls, total_tokens, len(runnable))
    tasks: list[AgentTask] = []
    skips: list[PlannedSkip] = []
    for p in specialists:
        items = sorted(by_agent.get(p.id, []), key=lambda i: (i.weakness_id, i.path, int(i.locator.get("start_line", 0)), i.ref))
        # Two rules can match the same lines; the same observation is handed over once.
        items = list({i.ref: i for i in items}.values())
        if len(items) >= p.activation.min_observations:
            caps = tuple(sorted({i.capability_id for i in items if i.capability_id}))
            tasks.append(AgentTask(f"{run_id}:{p.id}:{scope}", p.id, tuple(items), caps, calls, tokens))
            continue
        owned = [c for c in capabilities.values() if c["tool_id"] in p.owns_tools]
        declared = [plan.capabilities[c["id"]] for c in owned if plan is not None and c["id"] in plan.capabilities
                    and plan.capabilities[c["id"]].state == "skipped"]
        # Which of the specialist's own checks were applicable is decided before anything is said about input: one
        # capability being a documented skip says nothing about its siblings. A specialist owns several lockfile
        # capabilities now, so a tree that carries an npm lockfile and none of the others has an applicable check and a
        # skipped one at once, and "no supported input" would be false about a file that was read.
        applicable = [c for c in owned if plan is not None and plan.capabilities.get(c["id"]) is not None
                      and plan.capabilities[c["id"]].state == "applicable"]
        if applicable and any(c["weakness_id"] == "WK-002" for c in applicable):
            skips.append(PlannedSkip(p.id, SKIP_NO_MATCHES, "the dependency checks matched no advisory, so there is nothing to interpret"))
        elif declared:
            skips.append(PlannedSkip(p.id, SKIP_NO_INPUT, "; ".join(sorted({str(d.reason) for d in declared if d.reason}))))
        else:
            skips.append(PlannedSkip(p.id, SKIP_NOTHING, "no observation from this specialist's checks was assigned to it"))
    return LeadPlan(tuple(tasks), tuple(skips), rev_calls, rev_tokens)


@dataclass
class BudgetShares:
    """Deterministic carry-over of unused share. The reviewer inherits what the specialists leave."""

    pool_calls: int
    pool_tokens: int
    tasks_left: int
    reviewer_calls: int
    reviewer_tokens: int
    spent_calls: int = field(default=0)
    spent_tokens: int = field(default=0)

    def next_share(self) -> tuple[int, int]:
        n = max(self.tasks_left, 1)
        return max(self.pool_calls - self.spent_calls, 0) // n, max(self.pool_tokens - self.spent_tokens, 0) // n

    def record(self, calls: int, tokens: int) -> None:
        self.spent_calls += calls
        self.spent_tokens += tokens
        self.tasks_left = max(self.tasks_left - 1, 0)

    def reviewer_pool(self) -> tuple[int, int]:
        # What the specialists overshot their own pool by comes out of the reviewer's reserve, not out of thin air:
        # the pool difference is not clipped at zero before it is added.
        return (max(0, self.reviewer_calls + self.pool_calls - self.spent_calls),
                max(0, self.reviewer_tokens + self.pool_tokens - self.spent_tokens))
