"""R1.5 review fixes H3 and H4: no database, no sandbox."""
from __future__ import annotations

import copy

import pytest

from tracex.agents.lead import BudgetShares
from tracex.agents.models.budget import ReviewBudget
from tracex.engine.stages.specialist import clamped_share
from tracex.modules.findings.identity import cluster_candidates_apart, cluster_observations


def _o(start, end, rule="r1", wk="WK-001", path="app.js", origin="rule"):
    return {"weakness_id": wk, "locator": {"path": path, "start_line": start, "end_line": end}, "rule_id": rule, "origin": origin}


def _frozen(clusters):
    return [(c.weakness_id, c.path, c.start_line, c.end_line, c.fingerprint, c.ordinal, c.rule,
             [copy.deepcopy(o) for o in c.observations]) for c in clusters]


def _rule_part(clusters, n):
    return _frozen(clusters)[:n]


TOOL = [_o(10, 10), _o(40, 40, rule="r2")]


@pytest.mark.parametrize("cand", [
    _o(10, 10, rule="agent:AGT-001", origin="agent"),      # same lines as a rule cluster
    _o(8, 12, rule="agent:AGT-001", origin="agent"),       # covers a rule cluster
    _o(11, 12, rule="agent:AGT-001", origin="agent"),      # touches it from the side
    _o(10, 40, rule="agent:AGT-001", origin="agent"),      # spans two rule clusters
    _o(1, 100, rule="agent:AGT-001", origin="agent"),      # covers both
], ids=["same", "covering", "adjacent", "spanning-two", "covering-both"])
def test_h4_a_candidate_never_changes_a_rule_cluster(cand):
    alone = cluster_observations(copy.deepcopy(TOOL), None)
    mixed = cluster_candidates_apart(copy.deepcopy(TOOL), [copy.deepcopy(cand)], None)
    # the first clusters are the rule clusters, byte-identical to what the tools alone produce
    assert _rule_part(mixed, len(alone)) == _frozen(alone)
    assert len(alone) == 2, "two rule clusters stay two rule clusters"
    assert len(mixed) == 3 and mixed[2].observations == [cand]
    assert mixed[2].fingerprint not in {c.fingerprint for c in alone}


def test_h4_a_candidate_never_takes_a_rule_cluster_s_identity():
    """A candidate on the same lines as a rule cluster is still a second finding.

    It used to need a later ordinal to stay apart, because the key was the code-unit anchor and both sat in the same
    unit. The key now carries the rule (ERR-17) and a model candidate's rule is its agent's, so the two are separate by
    construction; the ordinal bump stays as the backstop for a candidate that ever does share a rule with a tool row.
    """
    mixed = cluster_candidates_apart([_o(10, 10)], [_o(10, 10, rule="agent:AGT-001", origin="agent")], None)
    assert mixed[0].fingerprint != mixed[1].fingerprint
    assert (mixed[0].rule, mixed[1].rule) == ("r1", "agent:AGT-001")
    assert mixed[0].ordinal == 0


def test_h3_specialist_overshoot_comes_out_of_the_reviewer_reserve():
    s = BudgetShares(pool_calls=8, pool_tokens=16000, tasks_left=1, reviewer_calls=4, reviewer_tokens=8000)
    assert s.reviewer_pool() == (12, 24000)
    s.record(10, 20000)  # overshoots its own pool of 8 calls / 16000 tokens
    assert s.reviewer_pool() == (2, 4000), "the overshoot is debited, not clipped to the pool"
    s.record(10, 20000)
    assert s.reviewer_pool() == (0, 0)


def test_h3_a_share_is_clamped_to_what_the_one_review_budget_still_holds():
    b = ReviewBudget(12, 24000)
    assert clamped_share(b, 50, 90000) == (12, 24000)
    r = b.reserve(5000)
    assert r is not None
    b.settle(r, 5000)
    calls_left = 12 - b.usage.calls
    assert clamped_share(b, 50, 90000) == (calls_left, b.remaining_tokens)
    b.stop()
    assert clamped_share(b, 5, 5) == (0, 0)
