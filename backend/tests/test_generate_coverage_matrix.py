"""scripts/generate_coverage_matrix.py renders the coverage matrix from the registry, and the committed section matches it.

The matrix is the coverage answer the review and the report both point at, so it is generated rather than written: a check
whose record changed must show its new language, tool or support state without anybody remembering to edit a second copy.
It is a section of docs/security.md between two markers, so the page keeps the prose and the inventory around it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tracex.deterministic.adjudicate import validation
from tracex.deterministic.catalog import Registry, load_registry

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("generate_coverage_matrix", ROOT / "scripts" / "generate_coverage_matrix.py")
assert spec and spec.loader
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)

OPEN = matrix.OPEN_MARKER
CLOSE = matrix.CLOSE_MARKER


def _check(
    check_id: str, weakness: str, *, languages: list[str], support_state: str = "implemented", limitations: list[str] | None = None
) -> dict:
    return {
        "id": check_id,
        "weakness_id": weakness,
        "languages": languages,
        "frameworks": ["npm"],
        "tool_id": "semgrep",
        "tool_version": "1.187.0",
        "support_state": support_state,
        "evidence_requirements": ["file_and_line_locator"],
        "limitations": limitations or [],
    }


def _registry() -> Registry:
    registry = Registry()
    registry.weaknesses = {"WK-001": {"id": "WK-001"}, "WK-002": {"id": "WK-002"}, "WK-003": {"id": "WK-003"}}
    registry.tools = {"semgrep": {"id": "semgrep", "version": "1.187.0"}}
    registry.capabilities = {
        "CAP-WK-002-b": _check("CAP-WK-002-b", "WK-002", languages=["json"]),
        "CAP-WK-001-z": _check(
            "CAP-WK-001-z", "WK-001", languages=["python"], support_state="supported", limitations=["Only the literal setting is read."]
        ),
        "CAP-WK-001-a": _check("CAP-WK-001-a", "WK-001", languages=["python", "javascript"]),
    }
    return registry


def test_the_rows_are_sorted_by_weakness_then_check() -> None:
    page = matrix.render(_registry())
    assert page.index("| CAP-WK-001-a |") < page.index("| CAP-WK-001-z |") < page.index("| CAP-WK-002-b |")


def test_the_summary_counts_what_the_rows_carry() -> None:
    page = matrix.render(_registry())
    assert "- 3 checks over 2 weaknesses, using 1 tool." in page
    assert "- Support states: implemented 2, supported 1." in page
    assert "- Languages: javascript 1, json 1, python 2." in page
    assert "- Tools: semgrep 3." in page
    # A weakness with no check is said out loud rather than dropped from the page.
    assert "- Weaknesses with no check: WK-003." in page


def test_a_row_carries_the_record_it_was_built_from() -> None:
    page = matrix.render(_registry())
    assert "| CAP-WK-001-z | WK-001 | python | npm | semgrep 1.187.0 | supported | yes | file_and_line_locator |" in page
    assert "- Only the literal setting is read." in page
    assert "No limitation is recorded for this check." in page


def test_the_summary_reports_four_numbers_and_never_one() -> None:
    """A single number is what a catalogue grows to hit: the concepts, the capabilities and the supported count are
    reported together, and the language and ecosystem coverage beside them."""
    page = matrix.render(_registry())
    summary = page.split("### Summary", 1)[1].split("### Checks", 1)[0]
    assert "concept" in summary and "capabilit" in summary and "supported" in summary
    assert "Languages:" in summary and "Ecosystems:" in summary


def test_a_row_says_whether_it_can_produce_a_validated_finding() -> None:
    """The column that answers the question the state column alone could not: an implemented check cannot validate."""
    page = matrix.render(_registry())
    rows = [line for line in page.splitlines() if line.startswith("| CAP-")]
    assert rows
    by_id = {row.split("|")[1].strip(): row for row in rows}
    assert "| supported | yes |" in by_id["CAP-WK-001-z"]
    assert "| implemented | no |" in by_id["CAP-WK-001-a"]


def test_the_can_validate_column_is_the_policy_verdict_and_not_a_second_copy_of_the_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The column asks the validation policy, so it cannot promise more than the policy that decides ``validated`` allows.

    A capability recorded as ``supported`` reads "yes" because ``capability_supported`` says pass, not because this
    script compared the support state to a string. Change the policy's verdict and the page changes with it: that is the
    mutation this test exists to catch, and a generator that restated the rule here would keep printing "yes".
    """
    assert matrix.capability_supported is validation.capability_supported
    assert "| supported | yes |" in matrix.render(_registry())

    def refuses(capabilities: list[dict]) -> validation.Predicate:
        return validation.Predicate("capability_supported", "fail", "the policy says no")

    monkeypatch.setattr(matrix, "capability_supported", refuses)
    page = matrix.render(_registry())
    assert "| supported | no |" in page
    assert "| supported | yes |" not in page


def test_rendering_twice_gives_the_same_bytes() -> None:
    assert matrix.render(_registry()) == matrix.render(_registry())


def test_splicing_replaces_the_section_and_leaves_the_rest_alone() -> None:
    document = f"# Page\n\nintro\n\n{OPEN}\nstale\n{CLOSE}\n\n## After\n\ntail\n"
    spliced = matrix.splice(document, "fresh\n")
    assert spliced == f"# Page\n\nintro\n\n{OPEN}\nfresh\n\n{CLOSE}\n\n## After\n\ntail\n"
    assert matrix.section_of(spliced) == "fresh\n"


def test_a_run_leaves_the_rest_of_the_page_byte_identical(tmp_path: Path) -> None:
    """The page belongs to whoever wrote it: a run replaces its own section and touches nothing else."""
    page = tmp_path / "page.md"
    original = f"# Page\n\nintro, with a `path` and a [link](x.md)\n\n{OPEN}\nstale\n{CLOSE}\n\n## After\n\ntail\n"
    page.write_text(original, encoding="utf-8")
    assert matrix.main(["--output", str(page)]) == 0
    written = page.read_text(encoding="utf-8")
    assert written != original
    assert written.split(OPEN)[0] == original.split(OPEN)[0]
    assert written.split(CLOSE)[1] == original.split(CLOSE)[1]
    assert matrix.section_of(written) == matrix.render(load_registry(ROOT))


def test_a_missing_marker_pair_is_an_error_and_not_an_append(tmp_path: Path) -> None:
    """No markers, no write: the section never lands at the end of a page that did not ask for it."""
    page = tmp_path / "page.md"
    original = "# Page\n\n## Something else\n\nno generated section here\n"
    page.write_text(original, encoding="utf-8")
    with pytest.raises(SystemExit):
        matrix.main(["--output", str(page)])
    assert page.read_text(encoding="utf-8") == original
    with pytest.raises(SystemExit):
        matrix.splice(f"# Page\n\n{CLOSE}\nstale\n{OPEN}\n", "fresh\n")


def test_the_committed_section_is_the_one_the_registry_renders() -> None:
    """The guard the CI job runs, held here as well: edit a check without regenerating and this fails."""
    committed = matrix.section_of((ROOT / "docs" / "security.md").read_text(encoding="utf-8"))
    assert committed == matrix.render(load_registry(ROOT))
    assert matrix.main(["--check"]) == 0


def _capability_keys(page: str) -> set[str]:
    """The capability ids the page's Checks table lists, read back out of the rendered text."""
    table = page.partition("### Checks")[2].partition("### Limitations")[0]
    return {line.split("|")[1].strip() for line in table.splitlines() if line.startswith("| CAP-")}


def test_the_committed_block_lists_exactly_the_registry_capabilities() -> None:
    """Set equality in both directions: a capability the page is missing fails, and so does a row the registry dropped."""
    committed = matrix.section_of((ROOT / "docs" / "security.md").read_text(encoding="utf-8"))
    assert _capability_keys(committed) == set(load_registry(ROOT).capabilities)


def test_the_comparison_is_a_set_and_not_a_count() -> None:
    """The guard catches a swap as well as a change in size, so it never needs a number kept in step by hand."""
    registry = _registry()
    page = matrix.render(registry)
    assert _capability_keys(page) == set(registry.capabilities)
    registry.capabilities["CAP-WK-002-c"] = _check("CAP-WK-002-c", "WK-002", languages=["json"])
    del registry.capabilities["CAP-WK-002-b"]
    assert len(registry.capabilities) == len(_capability_keys(page))  # the same total, and still not the same set
    assert _capability_keys(page) != set(registry.capabilities)
