"""The four merge rules, and the three cross-engine fixtures that prove a finding keeps every observation.

Detection catalogue, step 0.4. The step fails if two concepts merge into one finding, or if one engine's evidence is lost, so each
rule below is one test that names the rule it proves. The three cross-engine cases at the end are the fixtures closing
check 1 runs: two observations, one finding, both observation ids on it.
"""

from __future__ import annotations

from typing import Any

import pytest

from tracex.modules.findings.identity import canonical_identity, cluster_observations


def _observation(weakness_id: str, path: str, start: int, end: int, *, rule: str = "r", identity: str | None = None,
                 aliases: list[str] | None = None, observation_id: str | None = None) -> dict[str, Any]:
    observation: dict[str, Any] = {"weakness_id": weakness_id, "rule_id": rule,
                                   "locator": {"path": path, "start_line": start, "end_line": end}}
    if identity is not None:
        observation["identity"] = identity
        observation["payload"] = {"aliases": aliases or []}
    if observation_id is not None:
        observation["observation_id"] = observation_id
    return observation


def test_an_alias_collapses_into_the_one_name_the_group_shares() -> None:
    """The same advisory reported as GHSA-aaaa and as CVE-bbbb is one problem, not two."""
    left = _observation("WK-002", "package-lock.json", 0, 0, identity="npm:lodash@4.17.20|GHSA-aaaa",
                        aliases=["CVE-bbbb"], observation_id="obs-1")
    right = _observation("WK-002", "package-lock.json", 0, 0, identity="npm:lodash@4.17.20|CVE-bbbb",
                         aliases=["GHSA-aaaa"], observation_id="obs-2")
    assert canonical_identity(left) == canonical_identity(right)
    clusters = cluster_observations([left, right], None)
    assert len(clusters) == 1
    assert sorted(o["observation_id"] for o in clusters[0].observations) == ["obs-1", "obs-2"]


def test_an_exact_tuple_is_one_finding() -> None:
    """The same rule on the same lines, reported twice, is one finding holding both."""
    twice = [_observation("WK-001", "server.js", 10, 10, rule="tracex.wk-001", observation_id=f"obs-{n}")
             for n in (1, 2)]
    clusters = cluster_observations(twice, None)
    assert len(clusters) == 1
    assert len(clusters[0].observations) == 2


def test_two_engines_on_one_line_are_one_finding_that_keeps_both() -> None:
    """Cross-engine merge: the finding names both observations, so neither engine's evidence is lost."""
    semgrep = _observation("WK-016", "app.py", 42, 42, rule="tracex.wk-016.cors", observation_id="obs-sg")
    trivy = _observation("WK-016", "app.py", 42, 42, rule="trivy:AVD-X", observation_id="obs-tv")
    clusters = cluster_observations([semgrep, trivy], None)
    assert len(clusters) == 1
    assert sorted(o["observation_id"] for o in clusters[0].observations) == ["obs-sg", "obs-tv"]


def test_two_concepts_on_one_line_never_merge() -> None:
    """The rule that outranks the others: a merge across weaknesses hides one of them."""
    first = _observation("WK-001", "server.js", 42, 42, observation_id="obs-a")
    second = _observation("WK-016", "server.js", 42, 42, observation_id="obs-b")
    clusters = cluster_observations([first, second], None)
    assert len(clusters) == 2
    assert {c.weakness_id for c in clusters} == {"WK-001", "WK-016"}


CROSS_ENGINE_FIXTURES = [
    ("configuration", _observation("WK-016", "app.py", 42, 42, rule="tracex.wk-016", observation_id="obs-1"),
     _observation("WK-016", "app.py", 42, 42, rule="trivy:AVD-1", observation_id="obs-2")),
    ("dependency", _observation("WK-002", "package-lock.json", 0, 0, identity="npm:lodash@4.17.20|CVE-1",
                                observation_id="obs-1"),
     _observation("WK-002", "package-lock.json", 0, 0, identity="npm:lodash@4.17.20|GHSA-1", aliases=["CVE-1"],
                  observation_id="obs-2")),
    ("secret", _observation("WK-025", "config.py", 7, 7, rule="gitleaks:aws", observation_id="obs-1"),
     _observation("WK-025", "config.py", 7, 7, rule="internal:tx-wk-025", observation_id="obs-2")),
]


@pytest.mark.parametrize("name,left,right", CROSS_ENGINE_FIXTURES, ids=[case[0] for case in CROSS_ENGINE_FIXTURES])
def test_a_cross_engine_fixture_is_two_observations_and_one_finding(name: str, left: dict, right: dict) -> None:
    clusters = cluster_observations([left, right], None)
    assert len(clusters) == 1, name
    assert sorted(o["observation_id"] for o in clusters[0].observations) == ["obs-1", "obs-2"], name
    assert clusters[0].fingerprint
