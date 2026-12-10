"""Adapter conformance: the same seven shapes through every adapter, against stored tool output.

Rebuild plan section 3.4. Every adapter carries the same set: a normal output, an empty output, a malformed output, an
unknown rule id, a result with no location, a path with spaces and non-ASCII characters, and the same finding twice in
one file. The fixtures are the tool's own JSON as the tool writes it, stored under ``fixtures/adapters/<tool>/``.

Two guards keep this file honest. The expectation table must cover every fixture on disk, so a shape cannot be added
without saying what it should produce, and every shape asserts on the arithmetic the envelope enforces: what the tool
reported is either a finding, unmapped, or discarded with a reason.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.deterministic.adapters import ADAPTERS
from tracex.deterministic.adapters.base import AdapterRefused, RunContext
from tracex.deterministic.catalog import load_registry

FIXTURES = Path(__file__).parent / "fixtures" / "adapters"
CONTEXT = RunContext(snapshot_digest="sha256:" + "0" * 64, coverage="coverage:" + "1" * 64)
SHAPES = ("normal", "empty", "malformed", "unknown_rule", "no_location", "unicode_path", "duplicate")

#: What the normal shape must produce: the rule id the adapter writes, the path after the sandbox prefix is stripped,
#: and the first line. This is the golden the adapter is held to, per tool.
NORMAL: dict[str, tuple[str, str, int | None]] = {
    "semgrep": ("tracex.wk-001.session-cookie-secure-false", "src/app.js", 12),
    "gitleaks": ("gitleaks.aws-access-token", "src/config.js", 3),
    "osv-scanner": ("osv.npm.advisory-match", "package-lock.json", None),
    "trivy": ("trivy.dockerfile-root-user", "Dockerfile", 1),
    "ast-grep": ("wk-001-cookie-secure", "src/app.py", 12),
    "internal-checks": ("ic.npm.lifecycle-script", "package.json", 12),
}


def _adapter(tool_id: str) -> object:
    """The adapter as the tree ships it, check map included: a hand-built one proves nothing about the shipped set."""
    return ADAPTERS[tool_id]


@pytest.mark.parametrize("tool_id", sorted(ADAPTERS))
def test_every_adapter_declares_its_contract(tool_id: str) -> None:
    adapter = _adapter(tool_id)
    assert adapter.tool_id == tool_id  # type: ignore[attr-defined]
    assert adapter.tool_version in adapter.tested_versions  # type: ignore[attr-defined]
    assert adapter.cannot_express, "an adapter that cannot say what it cannot express is hiding something"  # type: ignore[attr-defined]
    assert (FIXTURES / tool_id).is_dir(), f"no stored output for {tool_id}"


@pytest.mark.parametrize("tool_id", sorted(ADAPTERS))
def test_every_fixture_on_disk_has_an_expectation(tool_id: str) -> None:
    """A new shape file with no expectation would otherwise be silently ignored by this file."""
    on_disk = {p.stem for p in (FIXTURES / tool_id).glob("*.json")}
    assert on_disk == set(SHAPES), f"{tool_id} carries {sorted(on_disk)}"


@pytest.mark.parametrize("tool_id", sorted(ADAPTERS))
@pytest.mark.parametrize("shape", SHAPES)
def test_the_seven_shapes(tool_id: str, shape: str) -> None:
    adapter = _adapter(tool_id)
    payload = (FIXTURES / tool_id / f"{shape}.json").read_bytes()

    if shape == "malformed":
        with pytest.raises(AdapterRefused) as refused:
            adapter.convert(payload, CONTEXT)  # type: ignore[attr-defined]
        assert refused.value.reason == "malformed"
        return

    result = adapter.convert(payload, CONTEXT)  # type: ignore[attr-defined]
    counts = result.counts()
    assert counts["received"] == counts["findings"] + counts["unmapped"] + counts["discarded"]

    if shape == "empty":
        assert counts["received"] == 0
        assert result.findings == ()
    elif shape == "normal":
        rule_id, path, line = NORMAL[tool_id]
        assert counts["received"] == 1
        assert len(result.findings) == 1, counts
        finding = result.findings[0]
        assert finding.reported_by[0].rule_id == rule_id
        assert finding.location.path == path
        assert finding.location.start_line == line
        assert finding.reported_by[0].tool_id == tool_id
        assert finding.coverage == CONTEXT.coverage
        assert finding.snapshot_digest == CONTEXT.snapshot_digest
    elif shape == "unknown_rule":
        # An unmapped rule is never given a weakness: it is either emitted with no weakness or counted as unmapped.
        assert counts["findings"] + counts["unmapped"] == counts["received"]
        assert all(finding.weakness is None for finding in result.findings)
    elif shape == "no_location":
        assert counts["findings"] == 0
        assert counts["discarded"] == 1
        assert "locator" in result.discarded[0].reason
    elif shape == "unicode_path":
        assert len(result.findings) == 1
        assert "ünïcode dir" in result.findings[0].location.path
        assert not result.findings[0].location.path.startswith("/work/src/")
    elif shape == "duplicate":
        # Adapters never dedupe: identity is the pipeline's job, and two identical results are two results.
        assert len(result.findings) == 2
        assert result.findings[0].finding_id == result.findings[1].finding_id


def test_a_version_the_adapter_was_not_tested_against_is_refused() -> None:
    """The rule from section 3.2: a finding whose tool version is not the pinned one is not evidence.

    Semgrep states its own version, so it is the tool this can be shown on. The others say nothing about their version
    and are recorded at the pinned one from their tool definition, which the next test holds them to.
    """
    payload = json.loads((FIXTURES / "semgrep" / "normal.json").read_text())
    payload["version"] = "1.188.0"
    with pytest.raises(AdapterRefused) as refused:
        _adapter("semgrep").convert(json.dumps(payload).encode(), CONTEXT)  # type: ignore[attr-defined]
    assert refused.value.reason == "version_untested"


def test_every_adapter_that_needs_a_check_map_is_shipped_with_the_catalogue_one() -> None:
    """A map that lives in the tool definition and is never read drops every finding at the registry boundary.

    Trivy's bundled check DS-0002 had a registry rule id in its definition that nothing passed to the adapter, so the
    one capability it proves could never produce a finding. The internal checks need no map: their check id is the rule
    id the catalogue defines from the same table, which the next assertion holds them to.
    """
    registry = load_registry()
    assert registry.errors == [], registry.errors[:3]
    definition = json.loads((repo_root() / "catalog" / "tools" / "trivy.json").read_text())
    adapter = ADAPTERS["trivy"]
    assert adapter.check_ids == definition["check_ids"], "trivy ships without the catalogue's check map"  # type: ignore[attr-defined]
    assert adapter.check_ids, "trivy ships with an empty map, so it can produce nothing"
    assert adapter.check_ids["DS-0002"] == "trivy.dockerfile-root-user"  # type: ignore[attr-defined]
    # Every capability Trivy ships must be reachable through the map. A check mapped to a rule no capability ships yet
    # is a row waiting on its capability (the two Terraform rows), not a broken map, so the guard is this direction.
    mapped = set(adapter.check_ids.values())  # type: ignore[attr-defined]
    for capability in registry.capabilities.values():
        if capability["tool_id"] == "trivy":
            assert capability["rule_id"] in mapped, f"{capability['id']} cannot be produced from the check map"
    internal = json.loads((repo_root() / "catalog" / "tools" / "internal-checks.json").read_text())
    assert set(internal["builtin_rules"]) <= set(registry.rules), "an internal check has no rule the catalogue defines"
    assert ADAPTERS["internal-checks"].tool_version == internal["version"]  # type: ignore[attr-defined]


def test_a_file_that_could_not_be_parsed_is_discarded_with_its_path() -> None:
    """A partial run states itself: the checks that did not run are a reason a reviewer reads, not silence."""
    payload = json.dumps({"results": [], "scanned": ["package.json"], "parse_errors": ["pyproject.toml"]}).encode()
    result = _adapter("internal-checks").convert(payload, CONTEXT)  # type: ignore[attr-defined]
    assert result.counts() == {"received": 1, "findings": 0, "unmapped": 0, "discarded": 1}
    assert "pyproject.toml" in result.discarded[0].reason


def test_a_tool_that_states_no_version_is_recorded_at_the_pinned_one() -> None:
    """Silence is not a refusal, but it is also not evidence of another version: the adapter's own pin is recorded."""
    for tool_id in sorted(set(ADAPTERS) - {"semgrep"}):
        result = _adapter(tool_id).convert((FIXTURES / tool_id / "normal.json").read_bytes(), CONTEXT)  # type: ignore[attr-defined]
        assert result.findings, tool_id
        assert all(r.tool_version == ADAPTERS[tool_id].tool_version for f in result.findings for r in f.reported_by)
