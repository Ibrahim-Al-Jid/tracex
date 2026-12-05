"""The validation ceiling: nothing in the tree can reach `validated` today (docs/foundation/validation-ceiling.md).

`validated` needs evidence level E3, and E3 needs every capability behind the candidate to be `supported`. Every
capability record is `implemented`, so the ceiling is E2/`needs_review` for every run, live or not. This test pins that
so the ceiling cannot move silently: promoting a capability has to fail here, and whoever promotes it updates the record
and the card with it.
"""
from __future__ import annotations

import json
from pathlib import Path

from tracex.intelligence.tools.registry import SUPPORT_STATES, load_registry
from tracex.modules.validation import policy

ROOT = Path(__file__).resolve().parents[2]
CAPABILITIES = ROOT / "capabilities"
LOC = {"path": "app.js", "start_line": 3, "end_line": 3}


def _states() -> dict[str, str]:
    return {json.loads(p.read_text())["id"]: json.loads(p.read_text())["support_state"]
            for p in sorted(CAPABILITIES.glob("*.json"))}


def test_no_capability_is_supported_today() -> None:
    states = _states()
    assert states, "no capability records found"
    promoted = {cid: state for cid, state in states.items() if state == "supported"}
    assert promoted == {}, (
        "a capability is now `supported`, so a validated finding is reachable and "
        "docs/foundation/validation-ceiling.md plus the P1-008 card have to be updated: " + repr(promoted))


def test_every_capability_state_is_on_the_ladder() -> None:
    assert set(_states().values()) <= set(SUPPORT_STATES)


def test_the_registry_reads_the_same_states_the_files_carry() -> None:
    reg = load_registry()
    assert {cid: cap["support_state"] for cid, cap in reg.capabilities.items()} == _states()


def test_an_implemented_capability_cannot_reach_e3() -> None:
    obs = {"kind": "rule_match", "rule_id": "r1", "weakness_id": "WK-001", "locator": dict(LOC), "payload": {},
           "capability": {"id": "CAP-1", "tool_id": "semgrep", "support_state": "implemented"}}
    subject = policy.Subject("WK-001", (obs,), {"app.js": 10}, frozenset({"app.js"}), frozenset({"r1"}))
    decision = policy.evaluate(subject)
    assert (decision.state, decision.level) == ("needs_review", "E2")
    assert any(p.name == "capability_supported" and p.state == "fail" for p in decision.predicates)


def test_a_supported_capability_is_what_opens_e3() -> None:
    obs = {"kind": "rule_match", "rule_id": "r1", "weakness_id": "WK-001", "locator": dict(LOC), "payload": {},
           "capability": {"id": "CAP-1", "tool_id": "semgrep", "support_state": "supported"}}
    subject = policy.Subject("WK-001", (obs,), {"app.js": 10}, frozenset({"app.js"}), frozenset({"r1"}))
    assert (policy.evaluate(subject).state, policy.evaluate(subject).level) == ("validated", "E3")
