"""scripts/check_traceability.py fails on a requirement with no row, on a row naming a file that is not there, and on
a row that claims more proof than it has."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_traceability", ROOT / "scripts" / "check_traceability.py")
assert spec and spec.loader
traceability = importlib.util.module_from_spec(spec)
spec.loader.exec_module(traceability)

HEADER = (
    "| Requirement | Story | Task(s) | Test(s) | Status | Proved by |\n"
    "|---|---|---|---|---|---|\n"
)
PRODUCT = (
    "# Product\n\n"
    "| ID | phase | Requirement | Acceptance / negative case |\n"
    "|---|---|---|---|\n"
    "| REQ-001 | Phase 1 | a thing | it works |\n"
    "| REQ-002 | Phase 1 | another thing | it works too |\n"
)
DELIVERY = (
    "# Delivery\n\n"
    "| Requirement | Story | Task(s) | Test(s) |\n"
    "|---|---|---|---|\n"
    "| REQ-001 | TRX-01 | P2 | TEST-001 |\n"
    "| REQ-002 | TRX-02 | P2 | TEST-002 |\n"
    "\n"
    "NFR-001/007 -> TEST-012; NFR-002 -> TEST-004.\n"
)


def _repo(tmp_path: Path, page: str) -> Path:
    """A checkout with the two Blueprint files, one real module and one real test file, and the page under test."""
    (tmp_path / "TraceX_Blueprint").mkdir(parents=True)
    (tmp_path / "TraceX_Blueprint" / "01-product.md").write_text(PRODUCT, encoding="utf-8")
    (tmp_path / "TraceX_Blueprint" / "08-delivery.md").write_text(DELIVERY, encoding="utf-8")
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "backend" / "tests" / "test_thing.py").write_text("", encoding="utf-8")
    (tmp_path / "backend" / "src").mkdir(parents=True)
    (tmp_path / "backend" / "src" / "thing.py").write_text("", encoding="utf-8")
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "docs" / "foundation").mkdir(parents=True)
    (tmp_path / "docs" / "foundation" / "known-gaps.md").write_text("# gaps\n", encoding="utf-8")
    (tmp_path / "docs" / "requirements-traceability.md").write_text(page, encoding="utf-8")
    return tmp_path


def _page(*rows: str) -> str:
    return "# Requirements traceability\n\n" + HEADER + "".join(f"{row}\n" for row in rows)


PROVED = "| REQ-001 | TRX-01 | P2 | TEST-001 | proved | `backend/src/thing.py`, `backend/tests/test_thing.py` |"
UNPROVEN = "| NFR-002 | n/a | n/a | TEST-004 | unproven | Phase 2 is planned (`docs/foundation/known-gaps.md`) |"


def test_a_page_where_every_requirement_has_a_row_passes(tmp_path: Path) -> None:
    page = _page(PROVED, "| REQ-002 | TRX-02 | P2 | TEST-002 | partial | `backend/src/thing.py` |", UNPROVEN,
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    assert traceability.check(_repo(tmp_path, page)) == []
    assert traceability.main(["--root", str(tmp_path)]) == 0


def test_a_requirement_with_no_row_is_named(tmp_path: Path) -> None:
    page = _page(PROVED, UNPROVEN,
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    problems = traceability.check(_repo(tmp_path, page))
    assert any(problem.startswith("REQ-002: declared in the Blueprint and has no row") for problem in problems)
    assert traceability.main(["--root", str(tmp_path)]) == 1


def test_a_row_naming_a_file_that_is_not_there_is_named(tmp_path: Path) -> None:
    page = _page(PROVED.replace("backend/src/thing.py", "backend/src/gone.py"), UNPROVEN,
                 "| REQ-002 | TRX-02 | P2 | TEST-002 | partial | `backend/src/thing.py` |",
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    assert any("names backend/src/gone.py, which does not exist" in problem
               for problem in traceability.check(_repo(tmp_path, page)))


def test_a_proved_row_with_only_test_ids_is_refused(tmp_path: Path) -> None:
    page = _page("| REQ-001 | TRX-01 | P2 | TEST-001/015 | proved | TEST-001 |", UNPROVEN,
                 "| REQ-002 | TRX-02 | P2 | TEST-002 | partial | `backend/src/thing.py` |",
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    problems = traceability.check(_repo(tmp_path, page))
    assert any("proved, but the row names no test file" in problem for problem in problems)


def test_an_unproven_row_may_not_name_a_test_and_must_name_the_ledger(tmp_path: Path) -> None:
    claims_a_test = UNPROVEN.replace("(`docs/foundation/known-gaps.md`)", "(`backend/tests/test_thing.py`)")
    no_ledger = UNPROVEN.replace("(`docs/foundation/known-gaps.md`)", "not recorded anywhere")
    for index, (row, expected) in enumerate(((claims_a_test, "unproven, but the row names the test file"),
                                             (no_ledger, "must name the gap ledger"))):
        page = _page(PROVED, "| REQ-002 | TRX-02 | P2 | TEST-002 | partial | `backend/src/thing.py` |", row,
                     "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
        problems = traceability.check(_repo(tmp_path / str(index), page))
        assert any(expected in problem for problem in problems)


def test_an_unknown_requirement_a_duplicate_and_a_short_row_are_named(tmp_path: Path) -> None:
    page = _page(PROVED, PROVED, "| REQ-999 | TRX-01 | P2 | TEST-001 | partial | `backend/src/thing.py` |",
                 "| REQ-002 | TRX-02 | P2 | TEST-002 | partial |", UNPROVEN,
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    problems = traceability.check(_repo(tmp_path, page))
    assert any("REQ-999: a row for a requirement the Blueprint does not declare" in problem for problem in problems)
    assert any("REQ-001: 2 rows, expected one" in problem for problem in problems)
    assert any("REQ-002: 5 columns, expected 6" in problem for problem in problems)


def test_the_status_must_be_one_of_the_three(tmp_path: Path) -> None:
    page = _page(PROVED.replace("| proved |", "| probably |"), UNPROVEN,
                 "| REQ-002 | TRX-02 | P2 | TEST-002 | partial | `backend/src/thing.py` |",
                 "| NFR-001 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |",
                 "| NFR-007 | n/a | n/a | TEST-012 | unproven | `docs/foundation/known-gaps.md` |")
    assert any("is not one of proved, partial, unproven" in problem
               for problem in traceability.check(_repo(tmp_path, page)))


@pytest.mark.parametrize(("path", "expected"), [
    ("backend/tests/test_thing.py", True),
    ("apps/web/src/features/scans/scan.test.tsx", True),
    ("apps/web/e2e/journeys.spec.ts", True),
    ("backend/src/thing.py", False),
    ("docs/foundation/known-gaps.md", False),
])
def test_what_counts_as_a_test_file(path: str, expected: bool) -> None:
    assert traceability.is_test_file(path) is expected


def test_the_committed_page_holds_together() -> None:
    """The page in this checkout passes its own check, so the CI job is green on the commit that adds it."""
    assert traceability.check(ROOT) == []
