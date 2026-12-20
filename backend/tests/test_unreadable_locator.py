"""A locator on a file nobody could read is not a locator outside the snapshot (ERR-13, IMP-10).

The validation stage counted a file's lines by opening it and skipped whatever it could not open, so an unreadable file
and an absent one looked the same to the policy: both missed the line-count map, both produced "not in the snapshot",
and both were rejected at E0. A candidate whose file is in the snapshot and merely unreadable here has not been checked
at all; rejecting it says the tool pointed outside the tree, which is a different and stronger claim.
"""
from __future__ import annotations

import os
from pathlib import Path

from tracex.deterministic.adjudicate import validation as policy
from tracex.engine.stages import validation as stage

OBSERVATION = {"kind": "rule_match", "rule_id": "semgrep.x", "weakness_id": "WK-014",
               "locator": {"path": "app.js", "start_line": 1, "end_line": 1}, "capability": None}


def _subject(**kwargs) -> policy.Subject:
    return policy.Subject("WK-014", (OBSERVATION,), kwargs.pop("line_counts", {}), frozenset({"app.js"}),
                          frozenset(), **kwargs)


def test_an_unreadable_file_is_unknown_and_leaves_the_candidate_for_a_person() -> None:
    decision = policy.evaluate(_subject(unreadable_paths=frozenset({"app.js"})))
    resolves = next(p for p in decision.predicates if p.name == "locator_resolves")
    assert resolves.state == "unknown"
    assert "could not be read" in resolves.detail
    assert decision.state == "needs_review", "nobody checked it; that is not the same as rejecting it"
    assert decision.level == "E1"


def test_a_file_the_snapshot_does_not_hold_is_still_rejected() -> None:
    decision = policy.evaluate(_subject())
    resolves = next(p for p in decision.predicates if p.name == "locator_resolves")
    assert resolves.state == "fail" and "not in the snapshot" in resolves.detail
    assert decision.state == "rejected" and decision.level == "E0"


def test_the_engine_keeps_the_two_apart(tmp_path: Path) -> None:
    (tmp_path / "readable.js").write_text("a\nb\n")
    (tmp_path / "locked.js").write_text("a\nb\n")
    os.chmod(tmp_path / "locked.js", 0)
    try:
        counts, unreadable = stage._line_counts(tmp_path, {"readable.js", "locked.js", "absent.js"})
    finally:
        os.chmod(tmp_path / "locked.js", 0o600)
    assert counts == {"readable.js": 2}
    # The counter reports every path it could not open; ``validate`` narrows that to the files the snapshot holds, so an
    # absent path stays absent and only a file that is there and unreadable becomes "unknown" (ERR-13).
    assert unreadable == {"locked.js", "absent.js"}
