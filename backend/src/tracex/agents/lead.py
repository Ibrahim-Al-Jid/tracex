"""The Analysis Lead: routing and budget shares, written as code (Blueprint 04, "Agents").

The lead is not an agent and has no model of its own. It reads the deterministic observations, hands each one to the
specialist that owns the tool that produced it, decides which specialist tasks run and which are skipped (with a reason),
and splits the review's model budget between them. It is pure: the same observations and limits give the same plan, and
nothing here calls a model, a tool or the database.

* Source and configuration observations go to AGT-001, dependency advisory matches to AGT-002 (TRX-18). A specialist with
  nothing assigned is skipped with a reason, never run on an empty list.
* A specialist whose checks had nothing to run on, for example the dependency checks without a lockfile, is skipped with
  the reason the plan recorded for that check.
* A declared policy or a declared link is not produced by a tool, so the tool-owner route above cannot reach it: it is
  given to the policy specialist (AGT-004) by its kind, one task per declaration, on an allocation of its own that comes
  from the limits and is taken from no one else's share (P6.3). The allocation has a cap for the whole review, and a
  declaration the cap leaves no room for is counted as not assessed rather than scheduled in part.
* The conditional reviewer is planned later, from validation's own result, and draws on the share set aside here.
* Shares: a third of calls and tokens is reserved for the reviewer. The rest is split evenly over the planned specialist
  tasks, and whatever a finished task did not use is split over the tasks still to run, then over the reviewer. The
  gateway's shared budget stays the hard stop; a share only decides how far one task may go before it must stop.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tracex.agents.profiles import AgentProfile, owner_of_tool
from tracex.agents.tasks import AgentTask, EvidenceItem
from tracex.deterministic.plan import ScanPlan
from tracex.seam import (
    DECLARED_REVIEWER_ID,
    BudgetShares,
    LeadPlan,
    PlannedSkip,
    PolicyBudget,
    evidence_item,
)

#: The names this module used to define and now re-exports from the seam, so every existing importer
#: keeps them.
__all__ = [
    "DECLARED_REVIEWER_ID",
    "BudgetShares",
    "LeadPlan",
    "PlannedSkip",
    "PolicyBudget",
    "evidence_item",
]

SKIP_NOTHING = "nothing_to_review"
SKIP_NO_INPUT = "no_supported_input"
SKIP_NO_MATCHES = "no_advisory_matches"

#: The observation kinds the policy specialist assesses (P6.3): a declared policy version, and a declared link between two
#: artifact versions. Neither is a finding, and neither is produced by a tool.
DECLARED_KINDS = frozenset({"declared_policy", "declared_link"})


def declared_item(obs: Mapping[str, Any]) -> EvidenceItem:
    """One declaration as the policy specialist sees it: its stable reference, no weakness, no capability, no locator.

    The reference is the producer's own - ``declared-policy:<artifact version>`` or ``declared-link:<left>:<right>`` -
    which is what a report can point back to the row it came from. It is also the item's ``ref``: the agent side builds
    an ``E-`` reference out of weakness, rule and locator, and a declaration has none of those, so hashing an empty
    triple would give every declaration the same handle. ``locator`` stays empty because a declaration has no position
    in the snapshot: the context names it by kind and reference and opens nothing.
    """
    payload = dict(obs.get("payload") or {})
    return EvidenceItem(ref=str(obs["ref"]), kind=str(obs.get("kind", "")), rule_id=str(obs["rule_id"]),
                        weakness_id=None, capability_id=None, locator={}, payload=payload)


def plan_declared(run_id: str, profiles: Mapping[str, AgentProfile], declared: Sequence[Mapping[str, Any]],
                  policy: PolicyBudget | None) -> tuple[list[AgentTask], list[str]]:
    """One task per declaration the allocation can pay for, and the references of those it cannot.

    A review with nothing declared plans nothing here, and a tree without the policy profile does the same, so adding
    this route changes no plan that had no declaration in it. The order is the declarations' own (kind, then reference),
    so two runs of the same scope plan the same tasks and the same ordinal in every task id.
    """
    reviewer = dict(profiles).get(DECLARED_REVIEWER_ID)
    if not declared or policy is None or reviewer is None or reviewer.role != "reviewer":
        return [], []
    tasks: list[AgentTask] = []
    not_assessed: list[str] = []
    for obs in sorted(declared, key=lambda o: (str(o.get("kind", "")), str(o.get("ref", "")))):
        if not policy.has_room_for(len(tasks)):
            not_assessed.append(str(obs["ref"]))
            continue
        ordinal = len(tasks) + 1
        tasks.append(AgentTask(f"{run_id}:{DECLARED_REVIEWER_ID}:{ordinal}", DECLARED_REVIEWER_ID,
                               (declared_item(obs),), (), policy.calls_per_declaration,
                               policy.tokens_per_declaration))
    return tasks, not_assessed


def split_budget(total_calls: int, total_tokens: int, tasks: int) -> tuple[int, int, int, int]:
    """(per-task calls, per-task tokens, reviewer calls, reviewer tokens) before any carry-over."""
    reviewer_calls, reviewer_tokens = total_calls // 3, total_tokens // 3
    pool_calls, pool_tokens = total_calls - reviewer_calls, total_tokens - reviewer_tokens
    n = max(tasks, 1)
    return pool_calls // n, pool_tokens // n, reviewer_calls, reviewer_tokens


def plan_tasks(run_id: str, scope: str, profiles: Mapping[str, AgentProfile], observations: Sequence[Mapping[str, Any]],
               plan: ScanPlan | None, capabilities: Mapping[str, Mapping[str, Any]], *, total_calls: int,
               total_tokens: int, policy: PolicyBudget | None = None) -> LeadPlan:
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
    declared_tasks, not_assessed = plan_declared(run_id, profiles, [obs for obs in observations
                                                                   if str(obs.get("kind", "")) in DECLARED_KINDS],
                                                policy)
    return LeadPlan(tuple(tasks), tuple(skips), rev_calls, rev_tokens, tuple(declared_tasks),
                    sum(t.max_calls for t in declared_tasks), sum(t.max_tokens for t in declared_tasks),
                    tuple(not_assessed))


