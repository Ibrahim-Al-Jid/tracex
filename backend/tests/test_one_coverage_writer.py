"""One module decides what a check's coverage is; a second decider is a defect, not a style question.

Detection catalogue, step 0.2. A coverage row says what a check did, and the report's limitations are derived from it, so two
modules that each decide a capability's state would let the same scan say two things. The decider is
``modules/reviews/coverage.py``: it is the only module that constructs a ``CoverageRecord``. ``engine/stages/publish.py``
inserts the rows it is handed and adds the rows that are not capabilities at all (``unclaimed:`` for a check no
capability owns, ``agent:`` for model work), and ``infrastructure/database/schema.py`` holds the six-state vocabulary
the table accepts. Both are allowed to name a state; neither may decide one.

The test carries a positive control: a source string that builds a record has to be reported by the same checker, so it
cannot pass by finding nothing.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tracex.infrastructure.database.schema import COVERAGE_STATES

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
DECIDER = "modules/reviews/coverage.py"


def builds_a_record(source: str) -> bool:
    """True when this source constructs a ``CoverageRecord``, wherever the name is imported from."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name == "CoverageRecord":
                return True
    return False


def states_passed(source: str) -> set[str]:
    """Every string literal handed to a record as its state, positionally or by keyword."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name != "CoverageRecord":
            continue
        args = list(node.args[1:2]) + [k.value for k in node.keywords if k.arg == "state"]
        out.update(a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return out


def test_the_checker_finds_a_record_when_there_is_one() -> None:
    """The positive control: without this, the set below could be empty because the check is blind."""
    assert builds_a_record('x = CoverageRecord("CAP-WK-001-express-session", "executed", None, 1, 1)\n')
    assert builds_a_record('import m\nx = m.CoverageRecord("a", "executed", None, 1, 1)\n')
    assert not builds_a_record('x = {"check_id": "a", "state": "executed"}\n')


def test_only_one_module_decides_a_check_s_state() -> None:
    deciders = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                      if builds_a_record(p.read_text(encoding="utf-8")))
    assert deciders == [DECIDER], deciders


def test_the_decider_speaks_only_the_table_s_vocabulary() -> None:
    """A state the table cannot hold is a row that never lands, so the decider may not invent one."""
    passed = states_passed((SRC / DECIDER).read_text(encoding="utf-8"))
    assert passed, "the decider builds records with literal states, or this test reads nothing"
    assert passed <= set(COVERAGE_STATES), passed - set(COVERAGE_STATES)
