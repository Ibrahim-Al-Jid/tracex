"""The finding schema, and the identity rule it shares with the database (rebuild plan section 3).

The parity test is the one that matters most: the schema and ``modules/findings/identity.py`` must produce the same
id for the same weakness and place, or a finding's id and the row it belongs to would disagree. It fails if either
side changes the format without the other.
"""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from tracex.core.findings import (
    SCHEMA_VERSION,
    SEVERITY_LEVELS,
    Confidence,
    Evidence,
    Finding,
    Location,
    Reporter,
    Severity,
    Weakness,
    finding_id_for,
    merge_reports,
)
from tracex.modules.findings.identity import FP_VERSION, fingerprint


def _finding(**overrides: object) -> Finding:
    base: dict[str, object] = {
        "snapshot_digest": "sha256:" + "0" * 64,
        "finding_id": finding_id_for("WK-001", "src/app.js", "function:publicApp", 0),
        "weakness": Weakness(weakness_id="WK-001", check_id="CAP-WK-001-express-session", family="rule",
                             cwes=("CWE-614",), title="Session cookie without the Secure attribute"),
        "location": Location(path="src/app.js", start_line=12, start_column=5, end_line=12, end_column=40),
        "reported_by": (Reporter(tool_id="semgrep", tool_version="1.187.0", rule_id="tracex.wk-001.cookie-secure",
                                 severity_hint="ERROR", raw_ref="results[0]"),),
        "severity": Severity(level="high", source="catalogue_default", scale="catalogue"),
        "confidence": Confidence(precision_hint="medium", validated=False),
        "evidence": Evidence(file_digest="sha256:" + "1" * 64, line_hash="sha256:" + "2" * 64, snippet="app.use(session({"),
        "coverage": "coverage:" + "3" * 64,
    }
    base.update(overrides)
    return Finding(**base)  # type: ignore[arg-type]


def test_the_identity_is_the_weakness_and_the_place_and_nothing_else() -> None:
    """Same weakness and place, different tool and version: one id. Different place: a different id."""
    one = finding_id_for("WK-001", "src/app.js", "function:publicApp", 0)
    assert one == finding_id_for("WK-001", "src/app.js", "function:publicApp", 0)
    assert one != finding_id_for("WK-001", "src/app.js", "function:adminApp", 0)
    assert one != finding_id_for("WK-001", "src/other.js", "function:publicApp", 0)
    assert one != finding_id_for("WK-014", "src/app.js", "function:publicApp", 0)
    assert one != finding_id_for("WK-001", "src/app.js", "function:publicApp", 1)


def test_the_schema_and_the_database_fingerprint_cannot_drift_apart() -> None:
    """The guard for the parity the module docstring promises: both formats, one id, from the same inputs."""
    want = hashlib.sha256(f"fp{FP_VERSION}|WK-016|server.js|route:POST /login|0".encode()).hexdigest()
    assert finding_id_for("WK-016", "server.js", "route:POST /login", 0) == want
    assert fingerprint("WK-016", "server.js", "route:POST /login", 0) == want


def test_the_schema_version_is_carried_and_pinned() -> None:
    assert SCHEMA_VERSION == 1
    assert _finding().schema_version == 1
    with pytest.raises(ValidationError):
        _finding(schema_version=2)


def test_a_finding_carries_at_least_one_reporter_and_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        _finding(reported_by=())
    with pytest.raises(ValidationError):
        _finding(confidence_note="an extra field nobody declared")


def test_a_finding_is_immutable() -> None:
    finding = _finding()
    with pytest.raises(ValidationError):
        finding.suppressed = True  # type: ignore[misc]


def test_severity_normalises_to_five_levels_and_unknown_is_reported_as_unknown() -> None:
    assert SEVERITY_LEVELS == ("critical", "high", "medium", "low", "unknown")
    assert Severity().level == "unknown"
    assert Severity().source == "rule_level"
    with pytest.raises(ValidationError):
        Severity(level="informational")  # type: ignore[arg-type]


def test_a_location_needs_a_path_and_an_ordered_region() -> None:
    with pytest.raises(ValidationError):
        Location(path="")
    with pytest.raises(ValidationError):
        Location(path="a.js", start_line=10, end_line=4)
    # A dependency finding has a file and no line: that is a location, and its region is the whole file.
    dependency = Location(path="package-lock.json")
    assert dependency.anchor_region == (1, 10**9)


def test_two_tools_reporting_one_problem_become_one_finding_with_two_reporters() -> None:
    semgrep = _finding()
    other = _finding(reported_by=(Reporter(tool_id="ast-grep", tool_version="0.38.5", rule_id="wk-001-cookie"),))
    merged = merge_reports(semgrep, other)
    assert merged.finding_id == semgrep.finding_id
    assert merged.tool_ids == ("semgrep", "ast-grep")
    assert len(merged.reported_by) == 2


def test_two_different_problems_are_refused_a_merge() -> None:
    one = _finding()
    other = _finding(finding_id=finding_id_for("WK-001", "src/app.js", "function:adminApp", 0))
    with pytest.raises(ValueError):
        merge_reports(one, other)


def test_a_severity_without_evidence_does_not_win_the_merge() -> None:
    """The plan's rule: the higher severity wins only if its locator resolved. Here the second has no evidence."""
    located = _finding()
    unlocated = _finding(severity=Severity(level="critical", source="rule_level", scale="tool"),
                         evidence=Evidence(), reported_by=(Reporter(tool_id="trivy", tool_version="0.77.0"),))
    merged = merge_reports(located, unlocated)
    assert merged.severity.level == "high"
