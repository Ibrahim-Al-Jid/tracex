"""The statement argument is followed by position and by the name it carries when passed by keyword.

A concept that names which sink argument can carry the value was only ever given the positional slice, so
``cursor.execute(sql='SELECT ' + name)`` produced nothing while the same statement written positionally produced a
finding: a false negative the selector introduced, not one the predicate had. The keyword is followed only when the
concept names it, so a bound parameter passed beside the statement stays quiet.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "checks"))

import flow_checks  # noqa: E402
from route_sink import reach_in_tree  # noqa: E402

SQL = next(c for c in flow_checks.CONCEPTS if c.id == "fc.python.sql-statement-built-strings")
WK041 = next(c for c in flow_checks.CONCEPTS if c.id == "fc.python.shell-command-built-string")

HANDLER = ("@app.route('/q')\n"
           "def lookup(request):\n"
           "    name = request.args['n']\n")


def _findings(source: str, concept=SQL) -> list:
    return list(reach_in_tree(ast.parse(source), concept, filename="app.py"))


def test_the_four_selector_cases_still_hold() -> None:
    assert len(_findings(HANDLER + "    cursor.execute('SELECT * FROM t WHERE n = ' + name)\n")) == 1
    assert _findings(HANDLER + "    cursor.execute('SELECT * FROM t WHERE n = %s', (name,))\n") == []
    assert _findings(HANDLER + "    cursor.execute('SELECT * FROM t WHERE n = %s', params=(name,))\n") == []
    assert _findings(HANDLER + "    cursor.execute('SELECT * FROM t WHERE n = 1')\n") == []


def test_a_statement_passed_by_keyword_is_a_flow() -> None:
    assert len(_findings(HANDLER + "    cursor.execute(sql='SELECT * FROM t WHERE n = ' + name)\n")) == 1


def test_a_bound_parameter_passed_by_keyword_beside_a_constant_statement_stays_quiet() -> None:
    assert _findings(HANDLER + "    query = 'SELECT * FROM t WHERE n = %s'\n"
                              "    cursor.execute(sql=query, params=(name,))\n") == []


def test_a_concept_that_names_no_argument_is_unchanged() -> None:
    """The WK-041 concept names no argument, so every argument is still checked and no keyword is singled out."""
    assert len(_findings("import subprocess\n" + HANDLER + "    subprocess.run(name, shell=True)\n", WK041)) == 1
    assert len(_findings("import subprocess\n" + HANDLER + "    subprocess.run(cmd=name, shell=True)\n", WK041)) == 1
