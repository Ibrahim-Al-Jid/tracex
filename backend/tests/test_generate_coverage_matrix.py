"""scripts/generate_coverage_matrix.py renders the coverage page from the registry, and the committed page matches it.

The page is the coverage answer the review and the report both point at, so it is generated rather than written: a check
whose record changed must show its new language, tool or support state without anybody remembering to edit a second copy.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from tracex.intelligence.tools.registry import Registry, load_registry

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("generate_coverage_matrix",
                                             ROOT / "scripts" / "generate_coverage_matrix.py")
assert spec and spec.loader
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


def _check(check_id: str, weakness: str, *, languages: list[str], support_state: str = "implemented",
           limitations: list[str] | None = None) -> dict:
    return {"id": check_id, "weakness_id": weakness, "languages": languages, "frameworks": ["npm"],
            "tool_id": "semgrep", "tool_version": "1.187.0", "support_state": support_state,
            "evidence_requirements": ["file_and_line_locator"], "limitations": limitations or []}


def _registry() -> Registry:
    registry = Registry()
    registry.weaknesses = {"WK-001": {"id": "WK-001"}, "WK-002": {"id": "WK-002"}, "WK-003": {"id": "WK-003"}}
    registry.tools = {"semgrep": {"id": "semgrep", "version": "1.187.0"}}
    registry.capabilities = {
        "CAP-WK-002-b": _check("CAP-WK-002-b", "WK-002", languages=["json"]),
        "CAP-WK-001-z": _check("CAP-WK-001-z", "WK-001", languages=["python"], support_state="supported",
                               limitations=["Only the literal setting is read."]),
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
    assert "| CAP-WK-001-z | WK-001 | python | npm | semgrep 1.187.0 | supported | file_and_line_locator |" in page
    assert "- Only the literal setting is read." in page
    assert "No limitation is recorded for this check." in page


def test_rendering_twice_gives_the_same_bytes() -> None:
    assert matrix.render(_registry()) == matrix.render(_registry())


def test_the_committed_page_is_the_one_the_registry_renders() -> None:
    """The guard the CI job runs, held here as well: edit a check without regenerating and this fails."""
    committed = (ROOT / "docs" / "security-analysis" / "coverage-matrix.md").read_text(encoding="utf-8")
    assert committed == matrix.render(load_registry(ROOT))
    assert matrix.main(["--check"]) == 0
