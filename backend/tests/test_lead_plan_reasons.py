"""The reason a specialist is skipped says which fact was true: no input, or input that matched nothing.

A specialist owns several capabilities now, and a tree can satisfy one of them while carrying none of the files the
others need. The plan used to answer "no supported input" as soon as any owned capability was a documented skip, which
was false about a tree whose lockfile was read and matched no advisory. These are the two general cases, not one
fixture: one owned capability applicable with another declared-skip is `no_advisory_matches`, and every owned capability
declared-skip is `no_supported_input`.
"""

from __future__ import annotations

from tracex.agents.lead import SKIP_NO_INPUT, SKIP_NO_MATCHES, plan_tasks
from tracex.agents.profiles import load_profiles
from tracex.deterministic.plan import CapabilityPlan, ScanPlan

DEPENDENCY_SPECIALIST = "AGT-002"


def _capabilities(states: dict[str, str]) -> dict[str, dict[str, object]]:
    """The dependency specialist's owned checks, as the catalogue describes them: WK-002, on the dependency tool."""
    return {cid: {"id": cid, "weakness_id": "WK-002", "tool_id": "osv-scanner", "rule_id": f"osv.{cid.lower()}"}
            for cid in states}


def _reasons(states: dict[str, str]) -> dict[str, str]:
    plan = ScanPlan(capabilities={cid: CapabilityPlan(cid, state, f"{cid} is {state}", ())
                                  for cid, state in states.items()})
    planned = plan_tasks("run-1", "scope-1", load_profiles(), [], plan, _capabilities(states),
                         total_calls=9, total_tokens=900)
    return {skip.agent_id: skip.reason for skip in planned.skips}


def test_one_applicable_and_one_declared_skip_means_the_input_was_there_and_matched_nothing() -> None:
    reasons = _reasons({"CAP-WK-002-npm-lockfile": "applicable", "CAP-WK-002-yarn-lockfile": "skipped"})
    assert reasons[DEPENDENCY_SPECIALIST] == SKIP_NO_MATCHES


def test_every_owned_check_declared_skip_means_there_was_no_supported_input() -> None:
    reasons = _reasons({"CAP-WK-002-npm-lockfile": "skipped", "CAP-WK-002-yarn-lockfile": "skipped"})
    assert reasons[DEPENDENCY_SPECIALIST] == SKIP_NO_INPUT
