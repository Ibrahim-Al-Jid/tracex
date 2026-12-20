"""Stable finding identity, merging, risk policy and coverage (TRX-18, TEST-006)."""
from __future__ import annotations

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.adjudicate.risk import assess
from tracex.modules.code_intelligence.model import CodeIndex, IndexedSymbol
from tracex.modules.findings.identity import cluster_observations
from tracex.modules.reviews.coverage import compute_coverage


def _obs(path, start, end, weakness="WK-001", rule="r1"):
    return {"weakness_id": weakness, "rule_id": rule, "locator": {"path": path, "start_line": start, "end_line": end}}


def _fn(path, name, start, end):
    return IndexedSymbol(f"{path}:{name}:{start}", path, name, "function", start, end, 0, 0)


def _index(*symbols):
    ix = CodeIndex()
    ix.symbols.extend(symbols)
    return ix


def test_identity_ignores_line_shifts():
    ix1 = _index(_fn("a.js", "setup", 5, 15))
    ix2 = _index(_fn("a.js", "setup", 25, 35))  # same function, 20 lines lower
    a = cluster_observations([_obs("a.js", 8, 8)], ix1)[0].fingerprint
    b = cluster_observations([_obs("a.js", 28, 29)], ix2)[0].fingerprint
    assert a == b


def test_distinct_root_causes_stay_separate_even_in_one_function():
    ix = _index(_fn("a.js", "setup", 1, 40))
    clusters = cluster_observations([_obs("a.js", 5, 5), _obs("a.js", 20, 20)], ix)
    assert len(clusters) == 2
    assert len({c.fingerprint for c in clusters}) == 2
    assert [c.ordinal for c in clusters] == [0, 1]


def test_same_weakness_in_different_functions_is_two_findings():
    ix = _index(_fn("a.js", "one", 1, 10), _fn("a.js", "two", 11, 20))
    clusters = cluster_observations([_obs("a.js", 3, 3), _obs("a.js", 13, 13)], ix)
    assert len({c.fingerprint for c in clusters}) == 2


def test_overlapping_observations_from_two_tools_merge_into_one_candidate():
    clusters = cluster_observations([_obs("a.js", 5, 7, rule="semgrep.r"), _obs("a.js", 6, 6, rule="other.r")], None)
    assert len(clusters) == 1 and len(clusters[0].observations) == 2


def test_different_weakness_at_same_place_is_not_merged():
    clusters = cluster_observations([_obs("a.js", 5, 5), _obs("a.js", 5, 5, weakness="WK-002")], None)
    assert len(clusters) == 2


def test_different_file_is_not_merged():
    assert len(cluster_observations([_obs("a.js", 5, 5), _obs("b.js", 5, 5)], None)) == 2


def test_a_finding_that_is_its_own_keeps_the_line_the_tool_read():
    """A secret and a misconfiguration carry a range; a dependency advisory has none and stays at zero."""
    secret = {"weakness_id": "WK-025", "rule_id": "gitleaks.aws-access-token",
              "locator": {"path": "settings.py", "start_line": 5, "end_line": 5},
              "identity": "settings.py|gitleaks.aws-access-token|5"}
    (cluster,) = cluster_observations([secret], None)
    assert (cluster.start_line, cluster.end_line) == (5, 5)
    advisory = {"weakness_id": "WK-001", "rule_id": "osv.GHSA-x",
                "locator": {"path": "package-lock.json", "advisory_id": "GHSA-x"},
                "identity": "package-lock.json|GHSA-x"}
    (cluster,) = cluster_observations([advisory], None)
    assert (cluster.start_line, cluster.end_line) == (0, 0)


def test_identity_is_independent_of_input_order():
    obs = [_obs("a.js", 5, 5, rule="x"), _obs("b.js", 9, 9)]
    one = [c.fingerprint for c in cluster_observations(obs, None)]
    two = [c.fingerprint for c in cluster_observations(list(reversed(obs)), None)]
    assert one == two


def test_identity_carries_the_rule_and_not_the_line():
    """The key is weakness | path | rule | ordinal (ERR-17), so the rule is part of it and a line is not.

    It used to be the code-unit anchor, which for a secret or a misconfiguration was built from an identity string
    carrying the line number: the same problem became a new finding when a line above it moved. The rule is the
    analyzer's stable id and does not move; the line does, so it is out of the key and the rank by line is the ordinal.
    """
    at_five = cluster_observations([_obs("a.js", 5, 5, rule="gitleaks.aws-access-token")], None)[0]
    ten_lines_down = cluster_observations([_obs("a.js", 15, 15, rule="gitleaks.aws-access-token")], None)[0]
    assert at_five.fingerprint == ten_lines_down.fingerprint
    renamed = cluster_observations([_obs("a.js", 5, 5, rule="gitleaks.other-rule")], None)[0]
    assert renamed.fingerprint != at_five.fingerprint


def test_risk_policy_follows_the_blueprint_table():
    wk = {"default_severity": "high"}
    assert assess(wk, "validated", 1).priority == "P1"
    assert assess({"default_severity": "critical"}, "validated", 1).priority == "P0"
    assert assess({"default_severity": "medium"}, "validated", 1).priority == "P2"
    assert assess({"default_severity": "low"}, "validated", 1).priority == "P3"
    assert assess(wk, "needs_review", 1).priority == "triage"  # never auto-escalated without validation
    assert assess(wk, "rejected", 1).priority == "excluded"


def test_unknown_severity_is_unassessed_and_never_downgraded():
    r = assess({}, "validated", 1)
    assert (r.severity, r.priority) == ("unassessed", "triage")
    assert assess(None, "validated", 1).priority == "triage"
    assert assess({"default_severity": "bogus"}, "validated", 1).severity == "unassessed"


def test_validated_without_evidence_has_low_confidence():
    assert assess({"default_severity": "high"}, "validated", 0).confidence == "low"
    assert assess({"default_severity": "high"}, "validated", 2).confidence == "high"


def test_coverage_comes_from_eligible_and_scanned_files():
    caps = {"CAP-1": {"id": "CAP-1", "languages": ["javascript"]}}
    files = [SnapshotFile("a.js", "0" * 64, 1, "javascript"), SnapshotFile("b.js", "1" * 64, 1, "javascript"),
             SnapshotFile("c.py", "2" * 64, 1, None)]
    done = compute_coverage(caps, files, {"a.js"})[0]
    assert (done.state, done.eligible, done.reviewed, done.reason) == ("executed", 2, 1, None)
    none_read = compute_coverage(caps, files, set())[0]
    assert none_read.state == "skipped" and none_read.reason
    na = compute_coverage(caps, [files[2]], set())[0]
    assert na.state == "not_applicable" and na.reason
