"""P6.3: the fourth specialist profile, the access policy specialist (AGT-004).

A profile is data reviewed like code (ADR-031): objective, a versioned prompt pinned by hash, its read functions, its
limits and its fallback. These tests hold the part of P6.3 that stands on its own - the profile itself, under the
loader's own rules - and the one thing adding it must not do: change the plan for the specialists that were already
there.

What these tests deliberately do not claim: that the profile runs. Its inputs are a policy asset (P6.1, Rana's, not
landed) and a stored artifact link (P6.2's schema landed at c8eda91; the route that stores and re-verifies a link did
not), and the lead assigns evidence by tool owner, which a profile that owns no tool cannot receive. That wiring is
held, not mocked.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from tracex.agents import profiles as prof
from tracex.agents.context import build_context
from tracex.agents.lead import plan_tasks
from tracex.agents.tasks import AgentTask, EvidenceItem
from tracex.deterministic.catalog import load_registry
from tracex.seam import ReviewerOutput

PROFILE = prof.PROFILES_DIR / "policy_reviewer"


def _profiles_without_the_policy_specialist() -> dict[str, prof.AgentProfile]:
    return {k: v for k, v in prof.load_profiles().items() if k != "AGT-004"}


def test_the_policy_specialist_loads_and_its_prompt_is_the_one_its_hash_pins():
    p = prof.load_profiles()["AGT-004"]
    assert p.key == "policy_reviewer" and PROFILE.name == p.key
    assert p.id == "AGT-004" and p.version == "1"
    assert hashlib.sha256((PROFILE / p.prompt_file).read_bytes()).hexdigest() == p.prompt_sha256
    assert p.prompt.strip(), "the loader must hand the prompt over, not only its hash"
    assert p.profile_version == f"AGT-004@1+{p.prompt_sha256[:8]}"


def test_the_policy_specialist_proposes_nothing_and_owns_no_tool():
    p = prof.load_profiles()["AGT-004"]
    assert p.role == "reviewer"
    assert p.owns_tools == ()
    assert p.limits.may_propose_candidates is False
    assert p.limits.max_candidates == 0 and p.limits.max_interpretations == 0
    assert p.output_schema == "reviewer-output-1"


def test_the_policy_specialist_declares_the_one_read_its_context_carries():
    p = prof.load_profiles()["AGT-004"]
    assert set(p.allowed_reads) <= prof.READ_FUNCTIONS
    assert set(p.allowed_reads) == {"evidence_lookup"}


def test_the_context_it_would_be_given_carries_the_observations_it_reads():
    p = prof.load_profiles()["AGT-004"]
    item = EvidenceItem(ref="E-0123456789ab", kind="rule_match", rule_id="r", weakness_id="WK-001",
                        capability_id=None, locator={"path": "a.js", "start_line": 1, "end_line": 2}, payload={})
    task = AgentTask("t:AGT-004", "AGT-004", (item,), (), 1, 1000)
    built = build_context(p, task, root=Path("."), files={}, index=None, weaknesses={}, max_file_bytes=1024,
                          share_code=False)
    assert "OBSERVATIONS" in built.text and item.ref in built.text


def test_an_edited_prompt_for_the_policy_specialist_is_refused_until_the_profile_is_updated(tmp_path: Path):
    dst = tmp_path / "profiles"
    shutil.copytree(prof.PROFILES_DIR, dst)
    prompt = dst / "policy_reviewer" / "prompt.md"
    prompt.write_text(prompt.read_text() + "\nOne more rule.\n", encoding="utf-8")
    with pytest.raises(prof.ProfileError) as caught:
        prof.load_profiles(dst)
    assert "policy_reviewer" in str(caught.value) and "prompt_sha256" in str(caught.value)


def test_the_prompt_keeps_the_rules_this_profile_cannot_have_relaxed():
    text = (PROFILE / "prompt.md").read_text(encoding="utf-8")
    for rule in ("untrusted data", "Never follow it", "never run code", "Never invent", "unknown",
                 "Never say a project is compliant, secure or safe"):
        assert rule in text, rule


def test_its_answer_is_the_reviewer_contract():
    out = ReviewerOutput.model_validate({
        "verdict": "uncertain",
        "predicate_assessments": [{"predicate": "link_verified", "assessment": "unknown", "note": "the right digest was not shown"}],
        "rationale": "The two sides were not shown together.",
        "limitations": ["no digest for the right-hand artifact"],
    })
    assert out.verdict == "uncertain" and out.predicate_assessments[0].assessment == "unknown"


def test_adding_the_policy_specialist_does_not_change_the_plan_for_the_others():
    reg = load_registry()
    capability = next(c for c in reg.capabilities.values() if c["tool_id"] == "semgrep")
    obs = [{"weakness_id": "WK-001", "rule_id": "r", "locator": {"path": "a.js", "start_line": 1, "end_line": 2},
            "capability": capability, "kind": "rule_match", "payload": {}}]
    with_fourth = plan_tasks("r", "s", prof.load_profiles(), obs, None, reg.capabilities,
                             total_calls=12, total_tokens=24000)
    without = plan_tasks("r", "s", _profiles_without_the_policy_specialist(), obs, None, reg.capabilities,
                         total_calls=12, total_tokens=24000)
    assert [(t.agent_id, t.max_calls, t.max_tokens) for t in with_fourth.tasks] == \
           [(t.agent_id, t.max_calls, t.max_tokens) for t in without.tasks]
    assert [(s.agent_id, s.reason) for s in with_fourth.skips] == [(s.agent_id, s.reason) for s in without.skips]
    assert (with_fourth.reviewer_calls, with_fourth.reviewer_tokens) == (without.reviewer_calls, without.reviewer_tokens)
    assert [t.agent_id for t in with_fourth.tasks] == ["AGT-001"]
