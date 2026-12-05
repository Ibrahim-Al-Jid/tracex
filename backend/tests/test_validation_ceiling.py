"""The validation ceiling: which capabilities can reach `validated` today (docs/foundation/validation-ceiling.md).

`validated` needs evidence level E3, and E3 needs every capability behind the candidate to be `supported`. On
6 December 2026 the product owner promoted CAP-WK-001-express-session to `supported`, so a rule-backed WK-001 candidate
now reaches E3 and is published `validated`. Every other capability is still `implemented`, so their candidates stay at
E2/`needs_review`. This test pins the exact promoted set so a further promotion cannot happen silently: it fails, and
whoever promotes a capability updates the record with it.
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


PROMOTED = {"CAP-WK-001-express-session": "supported"}


def test_the_promoted_set_is_exactly_this() -> None:
    states = _states()
    assert states, "no capability records found"
    promoted = {cid: state for cid, state in states.items() if state == "supported"}
    assert promoted == PROMOTED, (
        "the set of `supported` capabilities changed, so docs/foundation/validation-ceiling.md has to record which one "
        "moved and on what evidence, and the live-run record with it: " + repr(promoted))


def test_every_other_capability_is_still_implemented() -> None:
    others = {cid: state for cid, state in _states().items() if cid not in PROMOTED}
    assert set(others.values()) == {"implemented"}, others


def test_the_promoted_capability_has_the_evidence_its_state_claims() -> None:
    record = json.loads((CAPABILITIES / "CAP-WK-001-express-session.json").read_text())
    root = ROOT
    assert (root / record["fixtures"]["positive"]).is_dir()
    assert (root / record["fixtures"]["clean"]).is_dir()
    assert record["limitations"], "a supported capability has to state what it does not detect"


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
