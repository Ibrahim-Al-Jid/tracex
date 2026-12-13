"""The job-cancel statement has one home: ``infrastructure/jobs/leases.py``.

``modules/projects/service.py`` carried its own copy of "cancel every queued or leased job of this project" until it was
moved into ``leases.cancel_for_project``. That is the same drift the ``agent_runs`` close had: two copies of one write,
and a change that reaches one caller and not the other. Moving it is not enough on its own - nothing stopped the copy
being written again the next time a caller needs one - so this scan fails the moment a module outside ``leases.py``
writes that statement itself.

It reads ``text(...)`` calls rather than text, so a docstring or a comment that quotes the statement (this file's own
among them) is not a write and does not trip it.

Three blind spots a name-and-literal scan cannot see, named so nobody trusts it further than it goes: a copy that
writes the state in double quotes inside the SQL (``state="cancelled"``), which is the same statement to the database
and a different string here; a SQLAlchemy Core ``update(jobs)`` construct, which never reaches a ``text()`` call; and a
statement that arrives as a variable or an f-string, which this scan cannot read because it only looks at constant
literals. None exists in the tree today, and the Core form is the one to watch: ``verification.py`` and ``usage.py``
already write other tables that way.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
OWNER = "infrastructure/jobs/leases.py"
CANCEL = "update jobs set state='cancelled'"


def _sql_literals(tree: ast.AST) -> list[str]:
    """Every constant SQL string passed to a ``text(...)`` call, whitespace collapsed and lowercased."""
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if name != "text":
            continue
        argument = node.args[0]
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            found.append(" ".join(argument.value.split()).lower())
    return found


def test_no_module_outside_leases_writes_the_job_cancel_statement() -> None:
    offenders = [
        path.relative_to(SRC).as_posix()
        for path in sorted(SRC.rglob("*.py"))
        if path.relative_to(SRC).as_posix() != OWNER
        and any(CANCEL in sql for sql in _sql_literals(ast.parse(path.read_text(encoding="utf-8"))))
    ]
    assert offenders == [], f"a second copy of the job-cancel statement is back in {offenders}"


def test_the_scan_reads_a_text_call_and_ignores_prose() -> None:
    """A docstring and a comment quoting the statement are not writes; the call that runs it is."""
    source = (
        '"""UPDATE jobs SET state=\'cancelled\' is what no module outside leases may write."""\n'
        "# UPDATE jobs SET state='cancelled' in a comment is not a write either.\n"
        "def cancel(conn):\n"
        "    conn.execute(text(\"UPDATE jobs SET state='cancelled', lease_until=NULL WHERE project_id=:p\"))\n"
    )
    literals = _sql_literals(ast.parse(source))
    assert len(literals) == 1 and CANCEL in literals[0]
